"""Keyless Discovery Docket builder: DDGS + Wikipedia API + parallel full-text extraction.

Requires ZERO search API keys:
1. Primary search: ``ddgs`` (DuckDuckGo / multi-engine search run in a worker thread)
   across 2 complementary queries.
2. Automatic fallback: Official Wikipedia Action API when ``ddgs`` yields < 2 URLs.
3. Parallel extraction: ``httpx`` + ``trafilatura`` -> ``r.jina.ai`` clean-markdown fallback.

Produces an in-memory ``dict[str, SourceDocument]`` keyed ``SRC-1..SRC-N``.
Blocked/failed sources stay in the docket (``paywalled`` / ``timeout`` / ``unreachable``
with empty text) so the Tier 4 Bailiff handles them neutrally without penalty.
"""

from __future__ import annotations

import asyncio
import html as html_lib
import logging
import re
import unicodedata
import warnings
from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import quote, urlsplit, urlunsplit

import httpx
from ddgs import DDGS
from ddgs.exceptions import DDGSException, RatelimitException, TimeoutException

with warnings.catch_warnings():
    # trafilatura -> urllib3.contrib.socks emits a harmless DependencyWarning when
    # PySocks is absent; we never use SOCKS proxies.
    warnings.filterwarnings("ignore", message=r"SOCKS support in urllib3 requires")
    import trafilatura

from backend.config import (
    FETCH_TIMEOUT_SECONDS,
    JINA_READER_PREFIX,
    JINA_TIMEOUT_SECONDS,
    LAWYER_PROMPT_CHARS_PER_SOURCE,
    MAX_DISCOVERY_SOURCES,
    MAX_LAWYER_PROMPT_SOURCES,
    MAX_SOURCE_TEXT_CHARS,
    MIN_EXTRACTED_CHARS,
    SEARCH_TIMEOUT_SECONDS,
    WIKIPEDIA_API_URL,
    Settings,
    get_settings,
)
from backend.models import FetchStatus, SourceDocument, SourceOrigin

logger = logging.getLogger("perjury.discovery")

BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_WIKIPEDIA_USER_AGENT = "PERJURY-FactChecker/0.3 (https://perjury.app; educational hackathon)"
_BROWSER_HEADERS = {
    "User-Agent": BROWSER_USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
_BLOCKED_STATUSES = {401, 402, 403}
_MAX_HTML_CHARS = 2_000_000
_MAX_SEARCH_QUERY_CHARS = 160
_FALLBACK_DDGS_BACKENDS = "brave,yahoo,startpage,mojeek"
# Hard per-source ceiling: direct fetch + Jina fallback + slack.
_PER_SOURCE_CEILING_S = FETCH_TIMEOUT_SECONDS + JINA_TIMEOUT_SECONDS + 1.0

_EXCLUDED_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "tiktok.com",
    "instagram.com",
    "x.com",
    "twitter.com",
)

_PAYWALL_PATTERNS = re.compile(
    r"(subscribe (now )?to (continue|keep) reading|subscribers? only|"
    r"this (article|content) is (only )?(available|reserved) (to|for) (paid )?subscribers|"
    r"you('ve| have) reached your (free )?(article )?limit|"
    r"create a free account to (continue|read)|sign in to (continue|read) (this|the full)|"
    r"to continue reading,? (please )?(log ?in|sign in|subscribe)|"
    r"already a subscriber\?|start your free trial|purchase (this|a) subscription|"
    r"verify you are human|access denied|enable javascript and cookies to continue)",
    re.IGNORECASE,
)

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u2028\u2029\u2060\ufeff]")
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:[^()]|\([^)]*\))*\)")
_MD_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_MD_EMPHASIS_RE = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_HSPACE_RE = re.compile(r"[ \t\f\v]+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_JINA_PREAMBLE_RE = re.compile(
    r"\A(?:Title:.*\n)?(?:URL Source:.*\n)?(?:Published Time:.*\n)?(?:Warning:.*\n)*\s*(?:Markdown Content:\s*\n)?",
)
_HTML_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_JINA_TITLE_RE = re.compile(r"^Title:\s*(.+)$", re.MULTILINE)

_MAX_EXTRACTED_URLS = 4
_DISTILLED_AUDIT_QUERY_CHARS = 180
_TRAILING_URL_PUNCT = ".,;:!?\"]'"
_MD_OR_RAW_URL_RE = re.compile(
    r"\[[^\]]*\]\(\s*(?P<md_url>https?://(?:[^\s()<>]+|\([^\s()<>]*\))+)(?:\s+[\"'][^\"']*[\"'])?\s*\)"
    r"|(?P<raw_url>https?://[^\s<>\"'\[\]]+)",
    re.IGNORECASE,
)
_BARE_URL_STRIP_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_EMPTY_BRACKETS_RE = re.compile(r"\(\s*[,;:]?\s*\)|\[\s*\]")


def _clean_extracted_url(raw_url: str) -> str:
    """Strip trailing punctuation while preserving balanced parentheses in URLs (e.g. Wikipedia)."""
    url = raw_url.strip()
    while url:
        last = url[-1]
        if last in _TRAILING_URL_PUNCT:
            url = url[:-1]
        elif last == ")" and url.count(")") > url.count("("):
            url = url[:-1]
        else:
            break
    return url


def extract_urls_from_text(text: str) -> list[str]:
    """Extract up to 4 deduplicated HTTP(S) URLs (Markdown links & bare URLs) in appearance order."""
    if not text:
        return []
    seen: set[str] = set()
    extracted: list[str] = []
    for match in _MD_OR_RAW_URL_RE.finditer(text):
        candidate = match.group("md_url") or match.group("raw_url") or ""
        cleaned = _clean_extracted_url(candidate)
        if not cleaned.lower().startswith(("http://", "https://")):
            continue
        parts = urlsplit(cleaned)
        if not parts.netloc:
            continue
        key = _canonical_url(cleaned)
        if key in seen:
            continue
        seen.add(key)
        extracted.append(cleaned)
        if len(extracted) >= _MAX_EXTRACTED_URLS:
            break
    return extracted


def distill_search_query(text: str, max_chars: int = _DISTILLED_AUDIT_QUERY_CHARS) -> str:
    """Strip Markdown/raw URLs from a pasted chatbot answer and distill to ~180 chars for counter-search."""
    if not text:
        return ""
    without_md = _MD_LINK_RE.sub(r"\1", text)
    without_urls = _BARE_URL_STRIP_RE.sub(" ", without_md)
    without_empty = _EMPTY_BRACKETS_RE.sub(" ", without_urls)
    collapsed = " ".join(without_empty.split()).strip(" .,;:-")
    if len(collapsed) <= max_chars:
        return collapsed
    cut, _ = _truncate_at_word(collapsed, max_chars)
    return cut.strip(" .,;:-")


# ---------------------------------------------------------------------------
# Text & URL helpers
# ---------------------------------------------------------------------------
def normalize_text(text: str | None, max_chars: int = MAX_SOURCE_TEXT_CHARS) -> str:
    """Collapse whitespace while preserving punctuation and paragraph breaks."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = _ZERO_WIDTH_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _MD_IMAGE_RE.sub("", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _MD_HEADING_RE.sub("", text)
    text = _MD_EMPHASIS_RE.sub(r"\2", text)
    lines = (_HSPACE_RE.sub(" ", line).strip() for line in text.split("\n"))
    text = "\n".join(line for line in lines if line)
    if len(text) > max_chars:
        text = text[:max_chars].rstrip()
    return text


def looks_paywalled(text: str) -> bool:
    """Paywall boilerplate check; only trusted on short pages to avoid false positives."""
    if not text:
        return False
    return len(text) < 2500 and bool(_PAYWALL_PATTERNS.search(text))


def domain_of(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def is_excluded_domain(url: str) -> bool:
    dom = domain_of(url)
    return bool(dom) and any(dom == d or dom.endswith("." + d) for d in _EXCLUDED_DOMAINS)


def _canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), (parts.netloc or "").lower(), path, parts.query, ""))


def _short_query(query: str, max_words: int = 12) -> str:
    words = query.split()
    return " ".join(words[:max_words]).rstrip(" .,;:!?")


def _strip_html_tags(raw: str) -> str:
    return html_lib.unescape(_HTML_TAG_RE.sub("", raw or "")).strip()


def _truncate_at_word(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    cut = text[:limit]
    space = max(cut.rfind(" "), cut.rfind("\n"))
    if space > limit * 0.8:
        cut = cut[:space]
    return cut.rstrip(), True


def format_docket_for_lawyer(
    docket: dict[str, SourceDocument],
    max_sources: int = MAX_LAWYER_PROMPT_SOURCES,
) -> str:
    """Render up to ``max_sources`` ``ok`` sources for a lawyer prompt, capped per source."""
    blocks: list[str] = []
    for source_id, doc in docket.items():
        if doc.fetch_status != "ok" or not doc.cleaned_text:
            continue
        excerpt, truncated = _truncate_at_word(doc.cleaned_text, LAWYER_PROMPT_CHARS_PER_SOURCE)
        suffix = "\n[…excerpt truncated…]" if truncated else ""
        blocks.append(f"[{source_id}] {doc.title} ({doc.domain}) [{doc.origin}]\nURL: {doc.url}\n{excerpt}{suffix}")
        if len(blocks) >= max_sources:
            break
    if not blocks:
        return "(No admissible sources were retrieved.)"
    return "\n\n---\n\n".join(blocks)


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
@dataclass
class _Candidate:
    url: str
    title: str = ""
    body: str = ""
    origin: SourceOrigin = "web_search"


@dataclass
class _Resolved:
    status: FetchStatus
    text: str = ""
    title: str = ""


class DiscoveryService:
    def __init__(
        self,
        settings: Settings | None = None,
        http_client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = http_client
        self._owns_client = http_client is None
        self._transport = transport
        self.last_search_error: str | None = None

    # -- lifecycle -----------------------------------------------------------
    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                transport=self._transport,
                headers=_BROWSER_HEADERS,
                follow_redirects=True,
                timeout=httpx.Timeout(FETCH_TIMEOUT_SECONDS),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
        self._client = None

    async def __aenter__(self) -> "DiscoveryService":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # -- 2-tier keyless web search (DDGS -> Wikipedia API) -------------------
    @staticmethod
    def _ddgs_text_sync(q: str, max_results: int, backend: str = "auto") -> list[dict[str, Any]]:
        return DDGS().text(
            q,
            region="us-en",
            safesearch="moderate",
            max_results=max_results,
            backend=backend,
        )

    async def _ddgs_query(self, q: str, max_results: int) -> list[dict[str, str]]:
        trimmed = q.strip()[:_MAX_SEARCH_QUERY_CHARS]
        if not trimmed:
            return []
        raw_hits: list[dict[str, Any]] = []
        try:
            raw_hits = await asyncio.to_thread(self._ddgs_text_sync, trimmed, max_results, "auto")
        except (RatelimitException, TimeoutException, DDGSException) as exc:
            logger.warning("DDGS primary search warning for %r (%s); retrying alternate backends", trimmed[:80], exc)
            self.last_search_error = f"DDGS search warning ({type(exc).__name__}: {exc})"
            await asyncio.sleep(0.5)
            try:
                raw_hits = await asyncio.to_thread(
                    self._ddgs_text_sync, trimmed, max_results, _FALLBACK_DDGS_BACKENDS
                )
                self.last_search_error = None
            except Exception as retry_exc:  # noqa: BLE001
                self.last_search_error = f"DDGS retry failed ({type(retry_exc).__name__}: {retry_exc})"
                logger.warning("DDGS fallback backends failed for %r: %s", trimmed[:80], retry_exc)
                return []
        except Exception as exc:  # noqa: BLE001
            self.last_search_error = f"DDGS error ({type(exc).__name__}: {exc})"
            logger.warning("Unexpected DDGS error for %r: %s", trimmed[:80], exc)
            return []

        cleaned: list[dict[str, str]] = []
        for item in raw_hits or []:
            if not isinstance(item, dict):
                continue
            url = str(item.get("href") or item.get("url") or "").strip()
            if not url.lower().startswith(("http://", "https://")) or is_excluded_domain(url):
                continue
            cleaned.append(
                {
                    "url": url,
                    "title": str(item.get("title") or "").strip(),
                    "body": str(item.get("body") or item.get("snippet") or "").strip(),
                }
            )
        return cleaned

    async def _wikipedia_fallback(self, query: str, limit: int = 4) -> list[dict[str, str]]:
        srsearch = _short_query(query, max_words=10)[:_MAX_SEARCH_QUERY_CHARS]
        if not srsearch:
            return []
        params = {
            "action": "query",
            "list": "search",
            "srsearch": srsearch,
            "format": "json",
            "srlimit": str(limit),
        }
        try:
            resp = await self._http().get(
                WIKIPEDIA_API_URL,
                params=params,
                headers={"User-Agent": _WIKIPEDIA_USER_AGENT, "Accept": "application/json"},
                timeout=SEARCH_TIMEOUT_SECONDS,
            )
            if resp.status_code != 200:
                logger.warning("Wikipedia API returned HTTP %d for %r", resp.status_code, srsearch)
                return []
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Wikipedia API fallback failed for %r: %s", srsearch, exc)
            return []

        hits: list[dict[str, str]] = []
        for item in (payload.get("query") or {}).get("search") or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            slug = quote(title.replace(" ", "_"), safe="_(),-.:'")
            hits.append(
                {
                    "url": f"https://en.wikipedia.org/wiki/{slug}",
                    "title": f"{title} - Wikipedia",
                    "body": _strip_html_tags(str(item.get("snippet") or "")),
                }
            )
        return hits

    async def _search_urls(self, query: str, max_results: int) -> list[dict[str, str]]:
        """2-tier keyless discovery: concurrent DDGS queries -> Wikipedia Action API fallback."""
        query_a = query.strip()[:_MAX_SEARCH_QUERY_CHARS]
        query_b = f"{_short_query(query)} study evidence OR fact check"[:_MAX_SEARCH_QUERY_CHARS]

        res_a, res_b = await asyncio.gather(
            self._ddgs_query(query_a, max_results),
            self._ddgs_query(query_b, max_results),
        )

        # Interleave Query A and Query B while deduplicating & filtering excluded domains.
        merged: list[dict[str, str]] = []
        seen: set[str] = set()
        for idx in range(max(len(res_a), len(res_b))):
            for bucket in (res_a, res_b):
                if idx < len(bucket):
                    hit = bucket[idx]
                    url = hit.get("url", "").strip()
                    if not url or is_excluded_domain(url):
                        continue
                    key = _canonical_url(url)
                    if key not in seen:
                        seen.add(key)
                        merged.append(hit)

        if len(merged) < 2:
            logger.info("DDGS returned %d URL(s) for %r; querying Wikipedia Action API fallback", len(merged), query_a[:80])
            wiki_hits = await self._wikipedia_fallback(query, limit=4)
            for hit in wiki_hits:
                url = hit.get("url", "").strip()
                if not url:
                    continue
                key = _canonical_url(url)
                if key not in seen:
                    seen.add(key)
                    merged.append(hit)
            if merged:
                self.last_search_error = None

        return merged

    # -- extraction ----------------------------------------------------------
    @staticmethod
    def _extract_html(html: str, url: str) -> str:
        return trafilatura.extract(
            html[:_MAX_HTML_CHARS], url=url, include_comments=False, include_tables=True
        ) or ""

    async def _fetch_jina(self, url: str) -> tuple[int | None, str, str]:
        """Returns (status_code or None on timeout / -1 on network error, text, title)."""
        try:
            resp = await self._http().get(
                f"{JINA_READER_PREFIX}{url}",
                headers={"Accept": "text/plain", "X-Return-Format": "markdown"},
                timeout=JINA_TIMEOUT_SECONDS,
            )
        except httpx.TimeoutException:
            return None, "", ""
        except httpx.HTTPError as exc:
            logger.info("Jina reader error for %s: %s", url, exc)
            return -1, "", ""
        if resp.status_code != 200:
            return resp.status_code, "", ""
        body = resp.text
        title_match = _JINA_TITLE_RE.search(body[:500])
        body = _JINA_PREAMBLE_RE.sub("", body, count=1)
        return 200, normalize_text(body), (title_match.group(1).strip() if title_match else "")

    async def _resolve(self, cand: _Candidate) -> _Resolved:
        # 1. Direct fetch + trafilatura.
        blocked = False
        title = ""
        extracted_direct = ""
        try:
            resp = await self._http().get(cand.url, timeout=FETCH_TIMEOUT_SECONDS)
        except httpx.TimeoutException:
            return _Resolved("timeout")
        except httpx.HTTPError as exc:
            logger.info("Direct fetch failed for %s: %s", cand.url, exc)
            return _Resolved("unreachable")

        if resp.status_code in _BLOCKED_STATUSES:
            blocked = True
        elif resp.status_code >= 400:
            return _Resolved("unreachable")
        else:
            content_type = resp.headers.get("content-type", "").lower()
            if "html" in content_type or "xml" in content_type or not content_type:
                html = resp.text
                m = _HTML_TITLE_RE.search(html[:20000])
                title = normalize_text(m.group(1), 300) if m else ""
                extracted_direct = normalize_text(
                    await asyncio.to_thread(self._extract_html, html, str(resp.url))
                )
            elif content_type.startswith("text/plain"):
                extracted_direct = normalize_text(resp.text)

            if looks_paywalled(extracted_direct):
                blocked = True
                extracted_direct = ""
            elif len(extracted_direct) >= MIN_EXTRACTED_CHARS:
                return _Resolved("ok", extracted_direct, title)

        # 2. Jina reader fallback (401/402/403 or < 300 chars extracted).
        status, jina_text, jina_title = await self._fetch_jina(cand.url)
        resolved_title = jina_title or title
        if status == 200 and len(jina_text) >= MIN_EXTRACTED_CHARS and not looks_paywalled(jina_text):
            return _Resolved("ok", jina_text, resolved_title)

        # Only classify paywalled on actual 401/402/403 or explicit paywall boilerplate.
        if blocked or status in _BLOCKED_STATUSES or looks_paywalled(jina_text):
            return _Resolved("paywalled", "", resolved_title)

        # 3. Direct fetch was HTTP 200 (reachable, non-paywalled), just thin (< 300 chars):
        #    use best available extracted text + DDGS body snippet if present.
        best_text = jina_text if (status == 200 and len(jina_text) > len(extracted_direct)) else extracted_direct
        snippet = normalize_text(cand.body)
        if snippet:
            if best_text and snippet not in best_text:
                combined = normalize_text(f"{best_text}\n{snippet}")
            else:
                combined = best_text or snippet
            if combined:
                return _Resolved("ok", combined, resolved_title)
        if best_text:
            return _Resolved("ok", best_text, resolved_title)

        if status is None:
            return _Resolved("timeout", "", resolved_title)
        return _Resolved("unreachable", "", resolved_title)

    async def _resolve_bounded(self, cand: _Candidate) -> _Resolved:
        try:
            return await asyncio.wait_for(self._resolve(cand), timeout=_PER_SOURCE_CEILING_S)
        except asyncio.TimeoutError:
            return _Resolved("timeout")
        except Exception:  # noqa: BLE001 — one bad page must never sink the docket
            logger.exception("Unexpected error resolving %s", cand.url)
            return _Resolved("unreachable")

    # -- public API ----------------------------------------------------------
    @staticmethod
    def _dedupe(candidates: Iterable[_Candidate], filter_excluded: bool = False) -> list[_Candidate]:
        seen: set[str] = set()
        out: list[_Candidate] = []
        for c in candidates:
            if not c.url.lower().startswith(("http://", "https://")):
                continue
            if filter_excluded and is_excluded_domain(c.url):
                continue
            key = _canonical_url(c.url)
            if key in seen:
                continue
            seen.add(key)
            out.append(c)
        return out

    async def build_docket(
        self,
        query: str,
        extra_urls: list[str] | None = None,
        max_sources: int = MAX_DISCOVERY_SOURCES,
    ) -> dict[str, SourceDocument]:
        if max_sources < 1:
            raise ValueError("max_sources must be >= 1")
        self.last_search_error = None

        citations = self._dedupe(
            (
                _Candidate(url=_clean_extracted_url(u), origin="chatbot_citation")
                for u in (extra_urls or [])
                if u and u.strip()
            ),
            filter_excluded=False,
        )
        remaining = max(0, max_sources - len(citations))

        searched: list[_Candidate] = []
        search_query = distill_search_query(query) if citations else query.strip()
        if not search_query and query.strip():
            search_query = query.strip()[:_DISTILLED_AUDIT_QUERY_CHARS]
        if remaining and search_query:
            hits = await self._search_urls(search_query, max_sources)
            searched = [
                _Candidate(
                    url=str(h.get("url") or "").strip(),
                    title=str(h.get("title") or "").strip(),
                    body=str(h.get("body") or "").strip(),
                    origin="web_search",
                )
                for h in hits
                if isinstance(h, dict) and h.get("url")
            ]

        candidates = self._dedupe([*citations, *self._dedupe(searched, filter_excluded=True)])
        candidates = candidates[: max(max_sources, len(citations))]

        resolved = await asyncio.gather(*(self._resolve_bounded(c) for c in candidates))

        docket: dict[str, SourceDocument] = {}
        for idx, (cand, res) in enumerate(zip(candidates, resolved), start=1):
            source_id = f"SRC-{idx}"
            domain = domain_of(cand.url)
            docket[source_id] = SourceDocument(
                source_id=source_id,
                url=cand.url,
                title=(cand.title or res.title or domain or cand.url).strip()[:300],
                domain=domain,
                cleaned_text=res.text if res.status == "ok" else "",
                fetch_status=res.status,
                origin=cand.origin,
            )
        ok = sum(1 for d in docket.values() if d.fetch_status == "ok")
        logger.info("Docket built: %d sources (%d ok)", len(docket), ok)
        return docket
