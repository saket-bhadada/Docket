"""Instant Case File loader, SSE stream replayer, and TrialStore hydrator.

Loads ``backend/data/cached_cases/*.json`` on startup (skipping malformed files
with a warning) so judges can launch zero-latency courtroom replays that still
hydrate ``TrialStore`` for live counterfactual ``/re-vote`` and ``/stress-test``.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncGenerator, Optional

from pydantic import ValidationError

from backend.config import BACKEND_DIR
from backend.models import CachedCaseFile, CachedCaseMeta, SSEEvent
from backend.store.memory import StoredTrial, TrialStore

logger = logging.getLogger("perjury.case_cache")

DEFAULT_CACHE_DIR = BACKEND_DIR / "data" / "cached_cases"
DEFAULT_REPLAY_DELAY_S = 0.12


class CaseCacheService:
    """Manages pre-recorded Instant Case Files and isolated SSE session replays."""

    def __init__(
        self,
        cache_dir: Path = DEFAULT_CACHE_DIR,
        replay_delay_s: float = DEFAULT_REPLAY_DELAY_S,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.replay_delay_s = replay_delay_s
        self._cases: dict[str, CachedCaseFile] = {}
        self.reload()

    def reload(self) -> None:
        """Load and schema-validate all ``*.json`` case files from ``cache_dir``."""
        self._cases.clear()
        if not self.cache_dir.exists():
            logger.info("Cached cases directory %s does not exist yet.", self.cache_dir)
            return

        for path in sorted(self.cache_dir.glob("*.json")):
            try:
                raw_obj = json.loads(path.read_text(encoding="utf-8"))
                case_file = CachedCaseFile.model_validate(raw_obj)
                # Validate embedded StoredTrial and SSEEvent items upfront so replay cannot fail mid-stream.
                StoredTrial.model_validate(case_file.stored_trial)
                if not case_file.events:
                    raise ValueError("Cached case contains zero SSE events.")
                for evt in case_file.events:
                    SSEEvent.model_validate(evt)
            except (OSError, json.JSONDecodeError, ValidationError, ValueError) as exc:
                logger.warning("Skipping malformed cached case file %s: %s", path.name, exc)
                continue
            except Exception as exc:  # noqa: BLE001
                logger.warning("Unexpected error loading cached case %s: %s", path.name, exc)
                continue

            self._cases[case_file.meta.case_id] = case_file

        logger.info("Loaded %d cached instant case(s) from %s", len(self._cases), self.cache_dir)

    def list_cases(self) -> list[CachedCaseMeta]:
        """Return sorted metadata for ``GET /api/cases``."""
        return [self._cases[cid].meta for cid in sorted(self._cases)]

    def has_case(self, case_id: str) -> bool:
        return case_id in self._cases

    def get_case(self, case_id: str) -> Optional[CachedCaseFile]:
        return self._cases.get(case_id)

    async def replay_stream(
        self,
        case_id: str,
        trial_store: Optional[TrialStore],
        delay_s: float = DEFAULT_REPLAY_DELAY_S,
    ) -> AsyncGenerator[SSEEvent, None]:
        """Replay recorded SSE events under a fresh ``trial_id`` and hydrate ``trial_store``."""
        case_file = self.get_case(case_id)
        if case_file is None:
            raise KeyError(f"Cached case {case_id!r} not found.")

        fresh_trial_id = f"tr_cached_{case_id}_{uuid.uuid4().hex[:6]}"

        stored_payload = copy.deepcopy(case_file.stored_trial)
        stored_payload["trial_id"] = fresh_trial_id
        stored_payload["created_at"] = time.time()
        hydrated_trial = StoredTrial.model_validate(stored_payload)
        if trial_store is not None:
            trial_store.save(hydrated_trial)

        for idx, raw_evt in enumerate(case_file.events):
            if idx > 0 and delay_s > 0:
                await asyncio.sleep(delay_s)

            evt_data = copy.deepcopy(raw_evt.get("data") or {})
            if "trial_id" in evt_data:
                evt_data["trial_id"] = fresh_trial_id

            yield SSEEvent(
                event=str(raw_evt["event"]),
                trial_id=fresh_trial_id,
                timestamp=datetime.now(timezone.utc),
                data=evt_data,
            )
