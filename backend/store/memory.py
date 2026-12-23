"""Bounded LRU + TTL in-memory TrialStore (safe for Render's 512 MB free tier).

Only compact data is kept per trial: source *summaries* (no multi-KB
``cleaned_text``), verified exhibits, the credibility ledger and the ruling.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from typing import Callable

from pydantic import BaseModel, Field

from backend.models import (
    CredibilityLedger,
    Exhibit,
    JuryRuling,
    SourceSummary,
    TrialMode,
)

DEFAULT_MAX_TRIALS = 50
DEFAULT_TTL_SECONDS = 3600


class StoredTrial(BaseModel):
    trial_id: str
    mode: TrialMode
    input_text: str
    sources: list[SourceSummary] = Field(default_factory=list)
    exhibits: list[Exhibit] = Field(default_factory=list)
    credibility: CredibilityLedger = Field(default_factory=CredibilityLedger)
    ruling: JuryRuling | None = None
    meter_score: float = 50.0
    created_at: float = Field(default_factory=time.time)  # epoch seconds


class TrialStore:
    """Single-event-loop LRU cache with per-entry TTL measured from ``created_at``."""

    def __init__(
        self,
        max_trials: int = DEFAULT_MAX_TRIALS,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if max_trials < 1:
            raise ValueError("max_trials must be >= 1")
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be >= 1")
        self.max_trials = max_trials
        self.ttl_seconds = ttl_seconds
        self._clock = clock
        self._trials: OrderedDict[str, StoredTrial] = OrderedDict()

    def _is_expired(self, trial: StoredTrial, now: float) -> bool:
        return (now - trial.created_at) > self.ttl_seconds

    def _evict_expired(self, now: float) -> None:
        expired = [tid for tid, t in self._trials.items() if self._is_expired(t, now)]
        for tid in expired:
            del self._trials[tid]

    def save(self, trial: StoredTrial) -> None:
        now = self._clock()
        self._trials[trial.trial_id] = trial
        self._trials.move_to_end(trial.trial_id)
        self._evict_expired(now)
        while len(self._trials) > self.max_trials:
            self._trials.popitem(last=False)

    def get(self, trial_id: str) -> StoredTrial | None:
        trial = self._trials.get(trial_id)
        if trial is None:
            return None
        if self._is_expired(trial, self._clock()):
            del self._trials[trial_id]
            return None
        self._trials.move_to_end(trial_id)
        return trial

    def delete(self, trial_id: str) -> None:
        self._trials.pop(trial_id, None)

    def count(self) -> int:
        self._evict_expired(self._clock())
        return len(self._trials)
