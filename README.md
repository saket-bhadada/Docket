# PERJURY — Adversarial Courtroom Fact-Checking Engine

> **ForgeHacks Dec 2026** • Current Milestone: **Phase 1 of 6 (Foundation, Frozen Contracts, Multi-Provider LLM Client, Discovery Docket & Postman Harness)**

**PERJURY** turns black-box AI fact-checking into an auditable courtroom trial. Instead of trusting a single LLM summary, PERJURY gathers a shared **Discovery Docket** of primary web evidence, pits a **Prosecution Lawyer** (supporting the claim) against a **Defence Lawyer** (challenging the claim) who must submit verbatim source quotes as **Exhibits**, polices every exhibit through an automated **Bailiff** that catches fabricated quotes, cherry-picked **Context Amputation**, and causal overreach, and hands only verified evidence to a **3-Model Heterogeneous Jury** before letting users run **Counterfactual Re-Votes** and **Fragility Stress Tests**.

---

## Table of Contents

1. [System Architecture & 6-Phase Roadmap](#1-system-architecture--6-phase-roadmap)
2. [How Phase 1 Works Under the Hood](#2-how-phase-1-works-under-the-hood)
   - [Role-to-Model Fallback Roster (`backend/config.py`)](#21-role-to-model-fallback-roster-backendconfigpy)
   - [Unified Async JSON LLM Client (`backend/services/llm_client.py`)](#22-unified-async-json-llm-client-backendservicesllm_clientpy)
   - [3-Stage Discovery Docket Pipeline (`backend/services/discovery.py`)](#23-3-stage-discovery-docket-pipeline-backendservicesdiscoverypy)
   - [Frozen Pydantic v2 Data Contract & SSE Wire Protocol (`backend/models.py`)](#24-frozen-pydantic-v2-data-contract--sse-wire-protocol-backendmodelspy)
3. [Project Structure](#3-project-structure)
4. [Quickstart & Running the Server](#4-quickstart--running-the-server)
5. [Testing in Postman (Step-by-Step Guide)](#5-testing-in-postman-step-by-step-guide)
6. [Running Automated Tests](#6-running-automated-tests)

---

## 1. System Architecture & 6-Phase Roadmap

```mermaid
flowchart TD
    Req["TrialRequest (claim or chatbot_audit)"] --> Disc["DiscoveryService (Phase 1)\nDual Tavily Search + Trafilatura + Jina Fallback"]
    Disc --> Docket["In-Memory Discovery Docket\nSRC-1 .. SRC-6 (25k chars/source in RAM)"]
    Docket --> Pros["Prosecution Lawyer (Phase 3)\nOpening & Cross-Exam Exhibits"]
    Docket --> Def["Defence Lawyer (Phase 3)\nOpening & Cross-Exam Exhibits"]
    Pros --> Bailiff["Bailiff Verifier (Phase 2)\nRapidFuzz Quote Match + ±500-char Context Amputation Check"]
    Def --> Bailiff
    Bailiff -->|"ADMITTED / CONTESTED"| Jury["3-Model Heterogeneous Jury (Phase 4)\nGPT-OSS-120B + Qwen3.8-27B + Gemma-4-26B"]
    Bailiff -->|"PERJURY_* Struck + Credibility Penalty"| Ledger["CredibilityLedger\nProsecution / Defence Scores & Strikes"]
    Ledger --> Jury
    Jury --> Ruling["JuryRuling + SSE Live Stream\nSUPPORTED | REFUTED | UNVERIFIABLE"]
    Ruling --> CF["Counterfactual Engine (Phase 5)\nRe-Vote & Keystone Exhibit Stress Test"]
```

| Phase | Scope | Status |
| :--- | :--- | :--- |
| **Phase 1** | Config & model fallback chains, frozen Pydantic v2 schemas, unified async JSON LLM client, async Discovery Docket builder, Postman test harness | **Complete** |
| **Phase 2** | 4-tier Bailiff engine (`rapidfuzz` quote verification, `±500`-char Context Amputation detector, causal overreach check, credibility penalties) | Planned |
| **Phase 3** | Adversarial Prosecution & Defence lawyer agents (Opening + Cross-Examination rounds) | Planned |
| **Phase 4** | 3-model heterogeneous Jury deliberation, consensus math, and trial orchestrator SSE stream | Planned |
| **Phase 5** | Counterfactual Re-Vote (`/api/revote`), automated Stress Test (`/api/stress-test`), & pre-cached demo cases | Planned |
| **Phase 6** | Courtroom React/Vite frontend (`http://localhost:5173`) & Render stateless deployment | Planned |

---

## 2. How Phase 1 Works Under the Hood

### 2.1 Role-to-Model Fallback Roster (`backend/config.py`)

Every courtroom role maps to an ordered fallback chain across **Groq** (`https://api.groq.com/openai/v1`) and **OpenRouter** (`https://openrouter.ai/api/v1`) so rate limits (`429`) or provider hiccups never stall a live demo, while keeping the 3 jurors genuinely diverse across model families:

| Role | Priority 1 (Primary) | Priority 2 | Priority 3 | Priority 4 |
| :--- | :--- | :--- | :--- | :--- |
| `lawyer` | Groq `openai/gpt-oss-120b` | Groq `qwen/qwen3.8-27b` | Groq `openai/gpt-oss-20b` | — |
| `bailiff` | Groq `openai/gpt-oss-20b` | Groq `qwen/qwen3.8-27b` | Groq `openai/gpt-oss-120b` | — |
| `juror_1` | Groq `openai/gpt-oss-120b` *(OpenAI GPT-OSS)* | Groq `openai/gpt-oss-20b` | — | — |
| `juror_2` | Groq `qwen/qwen3.8-27b` *(Alibaba Qwen)* | Groq `openai/gpt-oss-20b` | OpenRouter `openrouter/free` | — |
| `juror_3` | OpenRouter `google/gemma-4-26b-a4b-it:free` *(Google Gemma)* | OpenRouter `google/gemma-4-31b-it:free` | OpenRouter `openrouter/free` | Groq `openai/gpt-oss-20b` |
| `baseline` | Groq `openai/gpt-oss-120b` | Groq `qwen/qwen3.8-27b` | — | — |

Key tuning constants in `backend/config.py`:
- **Timeouts:** `LLM_TIMEOUT_SECONDS = 20.0`, `FETCH_TIMEOUT_SECONDS = 6.0`, `JINA_TIMEOUT_SECONDS = 5.0`
- **Memory & Token Safety:** `MAX_DISCOVERY_SOURCES = 6`, `MAX_SOURCE_TEXT_CHARS = 25000` (kept in RAM for `rapidfuzz` quote verification and `±500`-char context slicing), `LAWYER_PROMPT_CHARS_PER_SOURCE = 2400` (prevents Groq free-tier TPM bursts)
- **Bailiff Thresholds & Penalties:** `FUZZY_MATCH_THRESHOLD = 82.0`, `CONTEXT_WINDOW_RADIUS = 500`, `FABRICATED = -25`, `CONTEXT_AMPUTATION = -20`, `OVERREACH = -10`, `UNREACHABLE = 0`

---

### 2.2 Unified Async JSON LLM Client (`backend/services/llm_client.py`)

`LLMClient` wraps `openai.AsyncOpenAI` lazily for both Groq and OpenRouter (sending `HTTP-Referer: https://perjury.app` and `X-Title: PERJURY` to OpenRouter):

1. **Schema-Guided JSON Mode:** Appends the target Pydantic v2 `model_json_schema()` to the system prompt and passes `response_format={"type": "json_object"}`.
2. **Adaptive Parameter Downgrade:** Passes `extra_body={"reasoning_effort": "low"}` for reasoning-capable models (`supports_reasoning_effort=True`). If a model rejects `reasoning_effort` or `response_format` with HTTP `400 BadRequestError`, `_invoke_provider` automatically retries without that parameter.
3. **Resilient JSON Extraction:** Strips `<think>...</think>` blocks, extracts ` ```json ... ``` ` code fences, or locates the outermost `{ ... }` object if a model includes conversational text.
4. **1-Shot Self-Repair Pass:** If JSON parsing or Pydantic validation fails, sends the exact validation error back to the **same model** at `temperature=0.0` once for instant correction.
5. **Automatic Chain Failover:** On missing provider key, HTTP `429` rate limit, timeout, `5xx` server error, or persistent schema failure, immediately advances to the next `ModelSpec` in `ROLE_MODELS[role]` and records `used_fallback=True`. If all models fail, raises `LLMAllFallbacksFailedError` with structured per-model diagnostics.

---

### 2.3 3-Stage Discovery Docket Pipeline (`backend/services/discovery.py`)

`DiscoveryService.build_docket(query, extra_urls, max_sources)` builds an in-memory `dict[str, SourceDocument]` (`SRC-1` .. `SRC-N`) within ~3–5 seconds:

1. **Parallel Dual-Query Search (Tavily):**
   - Fires two complementary `POST https://api.tavily.com/search` calls concurrently (`search_depth="basic"`, `include_raw_content=True`):
     - **Query A:** the claim directly (supporting/topical coverage)
     - **Query B:** `"{short_query} study evidence fact check OR limitations"` (methodology, caveats, and fact-checks)
   - Preserves any `extra_urls` first (`origin="chatbot_citation"`), interleaves Query A and Query B hits so both perspectives survive the `max_sources` cap, and deduplicates canonical URLs.
2. **3-Tier Parallel Full-Text Resolution (`asyncio.gather`):**
   - **Stage 1 — Zero-Hop Tavily Raw Content:** If Tavily already returned `raw_content` (`>= 600` chars) that isn't paywall boilerplate, normalizes it directly with **zero extra HTTP requests**.
   - **Stage 2 — Direct Async Fetch + Trafilatura:** Otherwise fetches HTML with a realistic browser `User-Agent` (`6s` timeout) and runs `trafilatura.extract(..., include_comments=False, include_tables=True)` in a worker thread.
   - **Stage 3 — Jina Reader Fallback (`https://r.jina.ai/{url}`):** Triggered when direct fetch hits `401/402/403`, paywall boilerplate, or thin JS-rendered HTML (`< 300` chars).
3. **Neutral Failure Classification & Normalization:**
   - Blocked sources stay in the docket with `fetch_status="paywalled"` (or `"timeout"` / `"unreachable"`) and `cleaned_text=""` so Phase 2's Bailiff marks citations to them `INADMISSIBLE_UNREACHABLE` (`0` credibility penalty) rather than falsely accusing a lawyer of fabrication.
   - `normalize_text()` collapses whitespace while keeping sentence punctuation intact for `rapidfuzz` and `±500`-char context windows, capping RAM text at `25,000` chars (`MAX_SOURCE_TEXT_CHARS`).
   - `format_docket_for_lawyer()` formats only `fetch_status == "ok"` documents capped at `2,400` chars (`LAWYER_PROMPT_CHARS_PER_SOURCE`) per source.

---

### 2.4 Frozen Pydantic v2 Data Contract & SSE Wire Protocol (`backend/models.py`)

All schemas shared across Phases 1–6 live in `backend/models.py`:
- **Enums:** `TrialMode`, `Side`, `TrialRound`, `BailiffStatus`, `VerdictLabel`, `JuryConsensus`
- **Discovery:** `TrialRequest`, `SourceDocument` (with `.to_summary()`), `SourceSummary`
- **Courtroom Exhibits & Bailiff:** `RawExhibitSubmission`, `ContextDiff`, `BailiffVerdict`, `Exhibit`, `CredibilityLedger`
- **Jury & Counterfactuals:** `JurorVote`, `JuryRuling`, `ReVoteRequest`, `ReVoteResponse`, `StressTestRequest`, `ExhibitFragility`, `StressTestResponse`
- **Server-Sent Events:** `SSEEvent.to_sse_wire()` outputs standard SSE frames:
  ```text
  event: exhibit_admitted
  data: {"event":"exhibit_admitted","trial_id":"...","timestamp":"...","data":{...}}

  ```

---

## 3. Project Structure

```text
Docket/
├── .gitignore
├── README.md
├── postman/
│   └── PERJURY_Phase1.postman_collection.json   # Ready-to-import Postman v2.1 collection
└── backend/
    ├── __init__.py
    ├── main.py                                  # FastAPI server & Phase 1 Postman test endpoints
    ├── config.py                                # Settings, constants & ROLE_MODELS fallback chains
    ├── models.py                                # Frozen Pydantic v2 schemas & SSEEvent wire helper
    ├── requirements.txt
    ├── pytest.ini
    ├── .env.example                             # Environment template
    ├── .env                                     # Local API keys (gitignored; hot-reloaded per request)
    ├── services/
    │   ├── __init__.py
    │   ├── llm_client.py                        # Unified Groq + OpenRouter async JSON client
    │   └── discovery.py                         # Async Tavily + Trafilatura + Jina docket builder
    ├── store/
    │   └── __init__.py
    ├── data/
    │   ├── cached_cases/.gitkeep
    │   └── benchmark/.gitkeep
    ├── scripts/.gitkeep
    └── tests/
        ├── __init__.py
        └── test_phase1.py                       # Offline unit tests + gated live smoke tests
```

---

## 4. Quickstart & Running the Server

### 1. Virtual Environment & Dependencies

**Windows (PowerShell):**
```powershell
cd d:\project\Docket\backend
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**WSL / Linux / macOS:**
```bash
cd backend
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure API Keys (Optional for Mock/URL Tests, Required for Live LLM & Tavily Search)

Open `backend/.env` and paste your keys (all offer free tiers):
```env
GROQ_API_KEY=gsk_...            # https://console.groq.com/keys
OPENROUTER_API_KEY=sk-or-...    # https://openrouter.ai/keys
TAVILY_API_KEY=tvly-...         # https://app.tavily.com (1,000 free searches/month)
ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
LOG_LEVEL=INFO
```
> **Hot-Reload Note:** `backend/main.py` reloads `backend/.env` on every request—you can paste keys into `backend/.env` while the server is already running and immediately click **Send** in Postman without restarting Uvicorn.

### 3. Start the FastAPI Server

Run from the repository root (`d:\project\Docket`):

**Windows (PowerShell):**
```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

**WSL / Linux / macOS:**
```bash
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

- **Base URL:** `http://127.0.0.1:8000`
- **Interactive Swagger UI:** `http://127.0.0.1:8000/docs`

---

## 5. Testing in Postman (Step-by-Step Guide)

### Fastest Way: Import the Included Postman Collection
1. Open **Postman** → click **Import** (top-left).
2. Drag and drop `postman/PERJURY_Phase1.postman_collection.json`.
3. Open **PERJURY — Phase 1 Verification Suite** in your Collections sidebar and click **Send** on requests `1` through `5`.

---

### Manual Postman Requests Reference

#### Request 1 — Check Health, Constants & Model Fallback Chains
- **Method & URL:** `GET http://127.0.0.1:8000/api/health`
- **What to check:** Confirms `"status": "ok"`, shows `"api_keys_configured": {"groq": ..., "openrouter": ..., "tavily": ...}`, all tuning penalties/thresholds, and each role's ordered model chain.

---

#### Request 2A — Discovery Docket (Offline Mock: Paywall + Timeout + HTML + Zero-Hop)
Works with **zero API keys**:
- **Method & URL:** `POST http://127.0.0.1:8000/api/phase1/discovery`
- **Headers:** `Content-Type: application/json`
- **Body (raw JSON):**
  ```json
  {
    "query": "Drinking 4 cups of coffee a day reduces all-cause mortality",
    "extra_urls": [],
    "max_sources": 6,
    "simulate_mock": true
  }
  ```
- **What to check:** `"status_counts"` returns `{"ok": 2, "paywalled": 1, "timeout": 1}`. Inspect `"lawyer_prompt_preview"` to see how only `"ok"` sources are formatted and capped at `2,400` chars while `"docket"` retains full normalized text.

---

#### Request 2B — Discovery Docket (Live Web Extraction Without Any API Keys)
Fetches and extracts a real live webpage via `httpx` + `trafilatura` (+ Jina fallback) even before adding `TAVILY_API_KEY`:
- **Method & URL:** `POST http://127.0.0.1:8000/api/phase1/discovery`
- **Body (raw JSON):**
  ```json
  {
    "query": "Coffee and mortality",
    "extra_urls": [
      "https://en.wikipedia.org/wiki/Health_effects_of_coffee"
    ],
    "max_sources": 3,
    "simulate_mock": false
  }
  ```
- **What to check:** `"mode": "live_direct_urls_only"`, `"origin": "chatbot_citation"` on `SRC-1`, clean normalized article text (capped at `25,000` chars in `docket.SRC-1.cleaned_text`), and a `2,400`-char excerpt in `lawyer_prompt_preview`.
- *(Once `TAVILY_API_KEY` is added to `backend/.env`, clear `extra_urls: []` and resend to run live parallel dual-query Tavily search!)*

---

#### Request 3A — LLM Client (Mock HTTP 429 Failover + Fence Stripping + 1-Shot JSON Repair)
Works with **zero API keys**:
- **Method & URL:** `POST http://127.0.0.1:8000/api/phase1/llm`
- **Body (raw JSON):**
  ```json
  {
    "role": "juror_1",
    "system_prompt": "You are an impartial fact-checking probe.",
    "user_prompt": "Claim: Pure water boils at 100 degrees Celsius at 1 atm.",
    "temperature": 0.2,
    "max_tokens": 400,
    "simulate_mock": true,
    "simulate_primary_429": true,
    "simulate_repair_pass": true
  }
  ```
- **What to check:**
  - Primary model `openai/gpt-oss-120b` hits simulated HTTP `429`.
  - Client fails over to `openai/gpt-oss-20b` (`"used_fallback": true`).
  - First response on fallback model has invalid JSON (`"confidence": "not-a-float"`), triggering the automatic 1-shot repair pass (`"provider_invocations": 3`) and returning validated `LLMProbeOutput` JSON.

---

#### Request 3B — LLM Client (Live Groq / OpenRouter Call)
Once `GROQ_API_KEY` and/or `OPENROUTER_API_KEY` are pasted in `backend/.env`:
- **Method & URL:** `POST http://127.0.0.1:8000/api/phase1/llm`
- **Body (raw JSON):**
  ```json
  {
    "role": "juror_1",
    "system_prompt": "You are an impartial fact-checking probe. Assess the user's claim concisely.",
    "user_prompt": "Claim: Pure water boils at 100 degrees Celsius at standard sea-level atmospheric pressure (1 atm).",
    "temperature": 0.2,
    "max_tokens": 500,
    "simulate_mock": false
  }
  ```
- Try changing `"role"` across `"juror_1"` (Groq GPT-OSS-120B), `"juror_2"` (Groq Qwen), `"juror_3"` (OpenRouter Gemma), `"lawyer"`, and `"bailiff"`.

---

#### Request 4 — Strict Pydantic v2 Contract Validation
- **Method & URL:** `POST http://127.0.0.1:8000/api/phase1/contracts/validate`
- **Valid Body (`200 OK`):**
  ```json
  {
    "mode": "claim",
    "input_text": "Drinking 4 cups of coffee a day reduces all-cause mortality",
    "cached_case_id": null
  }
  ```
- **Invalid Body (`422 Unprocessable Entity`):**
  ```json
  {
    "mode": "unknown_mode",
    "input_text": ""
  }
  ```

---

#### Request 5 — Real-Time Courtroom SSE Wire Stream
- **Method & URL:** `GET http://127.0.0.1:8000/api/phase1/sse-stream?trial_id=trial-postman-01&delay_ms=400`
- **What to check:** Postman displays a live Server-Sent Events stream arriving every `400ms`:
  1. `docket_ready`
  2. `exhibit_admitted` (`ADMITTED`, `+8.5` meter delta)
  3. `exhibit_struck` (`PERJURY_CONTEXT_AMPUTATION`, `-20` credibility penalty with `ContextDiff`)
  4. `jury_ruling` (`SPLIT` 2–1 ruling across GPT-OSS, Qwen, and Gemma)

---

## 6. Running Automated Tests

**Offline Deterministic Test Suite (no API keys or network required):**
```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_phase1.py -v
```

**Live API Smoke Tests (requires `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `TAVILY_API_KEY` in `backend/.env`):**
```powershell
$env:RUN_LIVE_TESTS=1
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_phase1.py -v -s
```
