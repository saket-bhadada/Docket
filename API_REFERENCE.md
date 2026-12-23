# PERJURY Backend — Complete API Reference (Phases 1–3)

**Base URL (Local Dev):** `http://127.0.0.1:8000`  
**Interactive Swagger UI:** `http://127.0.0.1:8000/docs`  
**ReDoc UI:** `http://127.0.0.1:8000/redoc`  
**OpenAPI JSON Spec:** `http://127.0.0.1:8000/openapi.json`

Start the server from the repo root (`d:\project\Docket`):
```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

---

## Quick Endpoint Summary

| # | Method | Path | Category | Response Type | External Keys Needed? | Purpose |
| :- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `GET` | `/` | Overview | `application/json` | No | Service metadata & quick endpoint index |
| 2 | `GET` | `/health` | Core | `application/json` | No | Health check: `{"status":"ok","service":"perjury-backend","phase":3,"active_trials":N}` |
| 3 | `POST` | `/api/trial/stream` | **Core** | `text/event-stream` (SSE) | `TAVILY_API_KEY` + `GROQ_API_KEY` (+ `OPENROUTER_API_KEY` for juror 3) | Live trial: Discovery → Lawyers → 4-Tier Bailiff → Cross-Exam → Blind 3-Model Jury |
| 3a | `GET` | `/api/trial/{trial_id}` | **Core (Phase 3)** | `application/json` | No | Stored trial record (in-memory, LRU 50 trials, 1 h TTL) |
| 3b | `POST` | `/api/trial/re-vote` | **Core (Phase 3)** | `application/json` | LLM keys | "Collapse the Case": pull admitted exhibits / reinstate struck lies, re-run blind jury |
| 3c | `POST` | `/api/trial/stress-test` | **Core (Phase 3)** | `application/json` | LLM keys | Leave-one-out fragility test → `FRAGILE — Single Point of Failure` or `ROBUST` |
| 4 | `GET` | `/api/health` | Diagnostics | `application/json` | No | Detailed diagnostics: `.env` status, API key booleans, tuning constants, and `ROLE_MODELS` fallback chains |
| 5 | `POST` | `/api/phase1/discovery` | Phase 1 Probe | `application/json` | Optional (`simulate_mock` or `extra_urls` need no keys) | Directly tests `DiscoveryService.build_docket` (Tavily search, `trafilatura` HTML extraction, Jina fallback) |
| 6 | `POST` | `/api/phase1/llm` | Phase 1 Probe | `application/json` | Optional (`simulate_mock: true` needs no keys) | Directly tests `LLMClient.call_json` per role, HTTP 429 model fallback, fence stripping, and 1-shot JSON repair |
| 7 | `POST` | `/api/phase1/contracts/validate` | Phase 1 Probe | `application/json` | No | Validates a `TrialRequest` payload against frozen Pydantic v2 contracts (`200` vs `422`) |
| 8 | `GET` | `/api/phase1/sse-stream` | Phase 1 Probe | `text/event-stream` (SSE) | No | Streams 4 sample `SSEEvent` frames offline to verify SSE wire parsing in Postman/clients |

---

## Core Phase 2 Endpoints

### 1. `GET /` — Service Overview
Returns basic service info and active route pointers.

- **URL:** `http://127.0.0.1:8000/`
- **Response (`200 OK`):**
  ```json
  {
    "service": "perjury-backend",
    "phase": 2,
    "docs_url": "/docs",
    "endpoints": {
      "health": "GET /health",
      "trial_stream": "POST /api/trial/stream",
      "detailed_health": "GET /api/health"
    }
  }
  ```

---

### 2. `GET /health` — Lightweight Health Check
Used by load balancers, Render health checks, and smoke scripts.

- **URL:** `http://127.0.0.1:8000/health`
- **Response (`200 OK`):**
  ```json
  {
    "status": "ok",
    "service": "perjury-backend",
    "phase": 2
  }
  ```

---

### 3. `POST /api/trial/stream` — Live Courtroom Trial SSE Stream
Runs the full Phase 2 adversarial courtroom pipeline and streams real-time Server-Sent Events (`SSEEvent.to_sse_wire()`):
1. Builds the primary-source **Discovery Docket** (`SRC-1..SRC-6`)
2. Runs **Prosecution** (`FALSE/MISLEADING/UNSUPPORTED`) and **Defence** (`TRUE/ACCURATE/SUPPORTED`) Opening Briefs concurrently
3. Runs the **4-Tier Bailiff Engine** (`rapidfuzz` quote match + `±500`-char context window + single batched LLM check) on `P-1..P-3` and `D-1..D-3`, updating the 50/50 Verdict Meter and `CredibilityLedger`
4. Runs 1-round **Cross-Examination** (`P-R1`, `D-R1`) concurrently and audits rebuttals through the Bailiff
5. Emits the deliberation handoff (`Phase 3 Jury` hook)

- **URL:** `http://127.0.0.1:8000/api/trial/stream`
- **Request Headers:** `Content-Type: application/json`
- **Response Headers:**
  - `Content-Type: text/event-stream; charset=utf-8`
  - `Cache-Control: no-cache`
  - `Connection: keep-alive`
  - `X-Accel-Buffering: no` *(disables reverse-proxy buffering on Render/Nginx)*

#### Request Body (`TrialRequest`)
| Field | Type | Required | Constraints / Options | Description |
| :--- | :--- | :--- | :--- | :--- |
| `mode` | `string` | Yes | `"claim"` \| `"chatbot_audit"` | `"claim"` fact-checks a statement; `"chatbot_audit"` also extracts any `http(s)://` citation URLs embedded in `input_text` into the docket first |
| `input_text` | `string` | Yes | `min_length = 1` | The claim or chatbot answer to put on trial |
| `cached_case_id` | `string \| null` | No | Default: `null` | Reserved for Phase 5 instant cached demo cases |

**Example JSON Body:**
```json
{
  "mode": "claim",
  "input_text": "Drinking 4 cups of coffee a day reduces all-cause mortality by 30%",
  "cached_case_id": null
}
```

**PowerShell `curl.exe` Command:**
```powershell
curl.exe -N -X POST http://127.0.0.1:8000/api/trial/stream -H "Content-Type: application/json" -d "{\"mode\":\"claim\",\"input_text\":\"Drinking 4 cups of coffee a day reduces all-cause mortality by 30%\"}"
```

#### Streamed SSE Event Sequence
Every SSE frame has wire format:
```text
event: <event_name>
data: {"event":"<event_name>","trial_id":"tr_a1b2c3d4e5","timestamp":"2026-12-22T...Z","data":{...}}

```

| Event Name | When Emitted | `data` Payload Fields |
| :--- | :--- | :--- |
| `trial_started` | Immediately on connection | `{ trial_id, mode, input_text, meter_score: 50.0, credibility: { prosecution: 100, defence: 100, prosecution_strikes: 0, defence_strikes: 0 } }` |
| `phase_update` | Before each pipeline stage | `{ phase: "discovery" \| "opening" \| "bailiff" \| "cross_exam" \| "deliberation", round?: "opening" \| "cross_exam", message, meter_score?, credibility? }` |
| `discovery_ready` | After `DiscoveryService.build_docket` | `{ sources: SourceSummary[], total_chars: int }` |
| `brief_submitted` | After each lawyer submits Opening or Cross-Exam | `{ side: "prosecution" \| "defence", round: "opening" \| "cross_exam", thesis: str, exhibit_count: int }` |
| `exhibit_admitted` | Bailiff verifies exhibit as `ADMITTED` | `{ exhibit: Exhibit, meter_score: float, credibility: CredibilityLedger }` |
| `objection_strike` | Bailiff flags `PERJURY_FABRICATED`, `PERJURY_CONTEXT_AMPUTATION`, `PERJURY_OVERREACH`, or `INADMISSIBLE_UNREACHABLE` | `{ exhibit: Exhibit, meter_score: float, credibility: CredibilityLedger }` *(includes `exhibit.bailiff.context_diff` red-diff offsets on `PERJURY_CONTEXT_AMPUTATION`)* |
| `trial_error` | Zero `ok` sources (`code: "NO_SOURCES"`, `recoverable: true`) or unhandled exception (`code: "INTERNAL_ERROR"`) | `{ code: str, message: str, recoverable: bool }` |
| `juror_voted` | *(Phase 3)* Each blind juror's vote, streamed as soon as it resolves | `{ vote: JurorVote }` |
| `verdict_reached` | *(Phase 3)* Final aggregated ruling (last event) | `{ ruling: JuryRuling, credibility: CredibilityLedger, total_duration_ms: int }` |

> A hung jury is reported as `ruling.consensus = "HUNG_JURY"` with `ruling.final_verdict = "HUNG_JURY"` and a populated `contradiction_summary`.

---

## Phase 3 Counterfactual Endpoints

### `GET /api/trial/{trial_id}`
Returns the `StoredTrial` (`trial_id, mode, input_text, sources[SourceSummary], exhibits, credibility, ruling, meter_score, created_at`). `404` if unknown or expired.

### `POST /api/trial/re-vote` (`ReVoteRequest` → `ReVoteResponse`)
```json
{
  "trial_id": "tr_a1b2c3d4e5",
  "removed_exhibit_ids": ["P-1"],
  "reinstated_exhibit_ids": [],
  "claim_fallback": null,
  "exhibits_fallback": null,
  "credibility_fallback": null,
  "original_verdict_fallback": null
}
```
- `removed_exhibit_ids`: admitted exhibits to pull from the record.
- `reinstated_exhibit_ids`: struck `PERJURY_FABRICATED` / `PERJURY_CONTEXT_AMPUTATION` exhibits to put back ("What If the Lie Passed?"); their credibility penalty and strike are restored.
- `*_fallback`: if the server restarted and the trial is gone from RAM, send `claim_fallback` + `exhibits_fallback` to re-vote statelessly. Otherwise `404`.
- Response: `{ trial_id, original_verdict, new_ruling, verdict_flipped, meter_shift, badges_awarded }` where `badges_awarded` is a map like `{"P-1": "KEYSTONE_EVIDENCE"}` or `{"D-2": "VERDICT_SAVING_OBJECTION"}` (only when the verdict flips).

### `POST /api/trial/stress-test` (`StressTestRequest` → `StressTestResponse`)
```json
{ "trial_id": "tr_a1b2c3d4e5", "max_exhibits_to_test": 4 }
```
Tests up to N scenarios (most-cited admitted exhibits removed one at a time + up to 2 most severe perjury strikes reinstated), 2 at a time. Response: `{ trial_id, classification, keystone_exhibit_ids, verdict_saving_objection_ids, results[ExhibitFragility] }`. Same `*_fallback` fields and `404` behaviour as re-vote.

#### Bailiff Tiers & Scoring Reference
| `bailiff.tier` | SSE Event | `credibility_penalty` | `meter_delta` | `is_admitted` | `is_struck` | Increments `*_strikes`? |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `ADMITTED` | `exhibit_admitted` | `0` | `+8.0` to `+12.0` | `true` | `false` | No |
| `PERJURY_OVERREACH` *(Tier 3)* | `objection_strike` | `-10` | `-10.0` | `true` | `false` | Yes |
| `PERJURY_CONTEXT_AMPUTATION` *(Tier 2)* | `objection_strike` | `-20` | `-12.0` | `false` | `true` | Yes |
| `PERJURY_FABRICATED` *(Tier 1)* | `objection_strike` | `-25` | `-15.0` | `false` | `true` | Yes |
| `INADMISSIBLE_UNREACHABLE` *(Tier 4)* | `objection_strike` | `0` | `0.0` | `false` | `true` | **No** *(neutral)* |

---

## Diagnostic & Phase 1 Postman Probe Endpoints

### 4. `GET /api/health` — Detailed Config, Key Readiness & Model Roster
Inspects live `.env` configuration (without ever exposing raw secret keys), tuning constants, and every role's fallback model chain.

- **URL:** `http://127.0.0.1:8000/api/health`
- **Response (`200 OK` excerpt):**
  ```json
  {
    "status": "ok",
    "service": "perjury-backend",
    "phase": 2,
    "env_file_exists": true,
    "api_keys_configured": {
      "groq": false,
      "openrouter": false,
      "tavily": false
    },
    "allowed_origins": ["http://localhost:5173", "http://127.0.0.1:5173"],
    "constants": {
      "LLM_TIMEOUT_SECONDS": 20.0,
      "FETCH_TIMEOUT_SECONDS": 6.0,
      "MAX_DISCOVERY_SOURCES": 6,
      "MAX_SOURCE_TEXT_CHARS": 25000,
      "LAWYER_PROMPT_CHARS_PER_SOURCE": 2400,
      "FUZZY_MATCH_THRESHOLD": 82.0,
      "CONTEXT_WINDOW_RADIUS": 500,
      "CREDIBILITY_PENALTIES": {
        "FABRICATED": -25,
        "CONTEXT_AMPUTATION": -20,
        "OVERREACH": -10,
        "UNREACHABLE": 0
      }
    },
    "role_models": {
      "lawyer": [...],
      "bailiff": [...],
      "juror_1": [...],
      "juror_2": [...],
      "juror_3": [...],
      "baseline": [...]
    }
  }
  ```

---

### 5. `POST /api/phase1/discovery` — Discovery Docket Probe
Tests `DiscoveryService.build_docket()` in isolation across 3 modes:
1. **Offline Mock (`simulate_mock: true`)** — Zero keys/network required; deterministically tests `ok`, `paywalled` (`403`), `timeout`, and zero-hop `raw_content`.
2. **Live Direct URL Extraction (`extra_urls: [...]`, `simulate_mock: false`)** — Zero API keys required; fetches live web pages via `httpx` + `trafilatura` (+ `r.jina.ai` fallback).
3. **Live Tavily Dual-Query Search (`simulate_mock: false` with `TAVILY_API_KEY` set)** — Runs parallel complementary Tavily searches + full-text extraction.

- **URL:** `http://127.0.0.1:8000/api/phase1/discovery`
- **Request Body:**
  ```json
  {
    "query": "Drinking 4 cups of coffee a day reduces all-cause mortality",
    "extra_urls": ["https://en.wikipedia.org/wiki/Health_effects_of_coffee"],
    "max_sources": 4,
    "simulate_mock": false
  }
  ```
- **Responses:**
  - `200 OK`: `{ mode, elapsed_ms, total_sources, status_counts, summaries, lawyer_prompt_preview, docket }`
  - `503 Service Unavailable`: Returned only when `simulate_mock=false`, `TAVILY_API_KEY` is empty, and `extra_urls` is empty.

---

### 6. `POST /api/phase1/llm` — Unified Async LLM Client Probe
Tests `LLMClient.call_json()` for any courtroom role (`"lawyer"`, `"bailiff"`, `"juror_1"`, `"juror_2"`, `"juror_3"`, `"baseline"`).

- **URL:** `http://127.0.0.1:8000/api/phase1/llm`
- **Request Body (Offline 429 Failover + 1-Shot JSON Repair Test):**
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
  *(Set `"simulate_mock": false` once `GROQ_API_KEY` / `OPENROUTER_API_KEY` are in `backend/.env` to call live models.)*
- **Responses:**
  - `200 OK`: `{ mode, role, provider, model_id, model_family, used_fallback, provider_invocations, latency_ms, parsed: { verdict_hint, confidence, one_line_summary, key_points } }`
  - `503 Service Unavailable`: Lists per-model failure reasons across the role's fallback chain if keys are missing or all models fail.

---

### 7. `POST /api/phase1/contracts/validate` — Frozen Pydantic v2 Contract Validator
Validates a `TrialRequest` JSON payload against `backend/models.py`.

- **URL:** `http://127.0.0.1:8000/api/phase1/contracts/validate`
- **Request Body:**
  ```json
  {
    "mode": "claim",
    "input_text": "Drinking 4 cups of coffee a day reduces all-cause mortality",
    "cached_case_id": null
  }
  ```
- **Responses:**
  - `200 OK`: `{ "valid": true, "normalized_request": {...}, "initial_credibility_ledger": {"prosecution": 100, "defence": 100, "prosecution_strikes": 0, "defence_strikes": 0} }`
  - `422 Unprocessable Entity`: Detailed Pydantic v2 field validation errors (e.g., invalid `mode` enum or empty `input_text`).

---

### 8. `GET /api/phase1/sse-stream` — Offline SSE Wire Stream Demo
Streams 4 deterministic sample courtroom `SSEEvent` frames (`docket_ready` → `exhibit_admitted` → `exhibit_struck` → `jury_ruling`) without needing API keys.

- **URL:** `http://127.0.0.1:8000/api/phase1/sse-stream?trial_id=trial-demo-001&delay_ms=300`
- **Query Parameters:**
  - `trial_id` *(string, default `"trial-demo-001"`)*
  - `delay_ms` *(integer `0..2000`, default `300`)* — Delay in milliseconds between streamed SSE events.
