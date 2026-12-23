# \\ PERJURY

**Put viral claims and raw AI chatbot answers on trial — adversarial AI counsel, deterministic quote verification, `±500`-char context-amputation diffs, counterfactual forensics, and a blind 3-model jury.**

Built for **ForgeHacks (Dec 2026)**.

- **Live Frontend (Vercel):** `https://<your-perjury-app>.vercel.app`
- **Live Backend API (Render):** `https://<your-perjury-api>.onrender.com`
- **Interactive Benchmark Dashboard:** `https://<your-perjury-app>.vercel.app/benchmark`
- **OpenAPI / Swagger Docs:** `https://<your-perjury-api>.onrender.com/docs`

---

## The 4 Core Innovations

### 1. 4-Tier Live Perjury Engine (Deterministic + Batched LLM Bailiff)
Every lawyer exhibit is audited **before** it ever reaches the Jury:
- **Tier 4 — `INADMISSIBLE_UNREACHABLE` (`0` penalty):** Unreachable, timed-out, or paywalled URLs are excluded neutrally rather than falsely scored as hallucinations.
- **Tier 1 — `PERJURY_FABRICATED` (`-25` credibility):** Deterministic `rapidfuzz.fuzz.partial_ratio_alignment` checks every submitted quote against the full scraped source (`< 82.0` fuzzy match or invented `source_id` -> immediate `OBJECTION` strike).
- **Tier 2 — `PERJURY_CONTEXT_AMPUTATION` (`-20` credibility):** Deterministically slices the exact **`±500`-character window** around the matched quote and inspects whether counsel clipped out surrounding negations, sample-size caveats, or contrast clauses — rendering an interactive red-highlighted **Context Diff Drawer** in the UI.
- **Tier 3 — `PERJURY_OVERREACH` (`-10` credibility, `CONTESTED`):** Admits verbatim quotes whose surrounding context is consistent, while penalizing causal or universalized extrapolations beyond what the text entails.

### 2. "Collapse the Case" Counterfactual Forensics
Once a verdict locks, anyone can interrogate the evidentiary record live:
- **Pull Any Admitted Exhibit:** Removes an exhibit from the record and re-runs the Blind 3-Model Jury live. If pulling an exhibit flips the verdict, it earns a **`KEYSTONE EVIDENCE`** badge.
- **"What If the Lie Passed?":** Temporarily reinstates a struck `PERJURY_FABRICATED` or `PERJURY_CONTEXT_AMPUTATION` exhibit (restoring its credibility penalty) to test whether an unchecked AI lie would have fooled the Jury — awarding **`VERDICT-SAVING OBJECTION`** when catching the lie saved the ruling.
- **Automated Fragility Stress Test:** Runs concurrent leave-one-out / reinstate-one sweeps to classify the ruling as **`ROBUST`**, **`FRAGILE`**, or **`INCONCLUSIVE`**, backed by stateless fallback payloads so counterfactuals survive Render free-tier worker restarts.

### 3. Blind 3-Model Jury (3 Independent Model Families)
Three distinct model families deliberate concurrently (`asyncio.as_completed`) while **blind** to struck perjury exhibits and lawyer rhetoric — seeing only admitted/contested exhibits and the `CredibilityLedger`:
- **Seat 1 (`juror_1`):** `openai/gpt-oss-120b` (OpenAI GPT-OSS via Groq)
- **Seat 2 (`juror_2`):** `qwen/qwen3.8-27b` (Alibaba Qwen via Groq)
- **Seat 3 (`juror_3`):** `google/gemma-4-26b-a4b-it:free` (Google Gemma via OpenRouter)

Produces **`3–0 UNANIMOUS`**, **`2–1 SPLIT`** (with an explicit **Dissenting Opinion** card), or **`HUNG JURY`** (when `avg_confidence < 0.60`, 3-way split, or majority `UNVERIFIABLE`).

### 4. 50-Claim Stratified Benchmark (`/benchmark`)
Evaluates **Single-Model Baseline** (`openai/gpt-oss-120b` without adversarial cross-exam or Bailiff enforcement) vs. **PERJURY** on the exact same Discovery Docket across 4 strata (`15 clearly_true`, `15 clearly_false`, `10 context_trap`, `10 chatbot_audit`), measuring **Verdict Accuracy**, **Unsupported Citation Rate**, **Perjury Tier Breakdown**, and **Hung-Jury Calibration**.

---

## Architecture Flow

```text
Input Claim or Pasted AI Chatbot Answer (Claim Mode | Chatbot Audit Mode)
   │
   ▼
[1. Keyless Discovery Docket]  ──► Extracts cited URLs ([chatbot_citation]) + ddgs web search
   │                               + Wikipedia API fallback + parallel trafilatura / r.jina.ai scrape
   ▼
[2. Parallel Opening Briefs]   ──► Prosecution (argues FALSE/UNSUPPORTED) ║ Defence (argues TRUE/SUPPORTED)
   │
   ▼
[3. 4-Tier Live Bailiff]       ──► rapidfuzz quote alignment + ±500-char slicer + single batched LLM check
   │                               ──► Emits exhibit_admitted OR objection_strike (+ ContextDiff offsets)
   ▼
[4. 1-Round Cross-Examination] ──► Targeted rebuttals P-R1 & D-R1 exploiting opponent perjury strikes
   │                               ──► Audited again through the 4-Tier Bailiff
   ▼
[5. Blind 3-Model Jury]        ──► GPT-OSS-120B ║ Qwen-3.8-27B ║ Gemma-4-26B vote concurrently
   │
   ▼
[6. Real-Time POST SSE Stream] ──► Live Verdict Meter + SVG Evidence Board + Counterfactual Forensics
```

---

## Local Quickstart

Only **two** API keys are required (`GROQ_API_KEY` and `OPENROUTER_API_KEY`) — web discovery runs **100% keyless**.

### 1. Backend (`FastAPI` on `:8000`)

```bash
# From repo root:
python -m venv backend/.venv

# Windows PowerShell:
.\backend\.venv\Scripts\Activate.ps1
# macOS / Linux / WSL:
# source backend/.venv/bin/activate

pip install -r backend/requirements.txt

# Copy .env template and add GROQ_API_KEY + OPENROUTER_API_KEY
cp backend/.env.example backend/.env

# Start API server
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

### 2. Frontend (`React + Vite + Tailwind` on `:5173`)

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` (and `http://localhost:5173/benchmark` for the benchmark dashboard).

---

## Cache Generation, 50-Claim Benchmark & Verification Scripts

```bash
# 1. Run offline deterministic test suites (Backend + Frontend)
pytest backend/tests/ -v
node frontend/scripts/verify_phase5.mjs

# 2. Re-record the 3 zero-latency Instant Case files atomically from live trials
#    (or pass --seed-offline for deterministic schema-validated offline fixtures)
python backend/scripts/generate_cache.py

# 3. Run the 50-claim stratified benchmark (JSONL checkpointed, resumable, 8s rate-limit backoff)
python backend/scripts/run_benchmark.py --resume --delay 2.5

# 4. Run the 8-check end-to-end production verifier (local or live Render + Vercel)
python backend/scripts/verify_production.py \
  --backend-url http://127.0.0.1:8000 \
  --frontend-url http://localhost:5173
```

---

## Production Deployment (Render + Vercel)

### Backend on Render (Free Web Service via `render.yaml`)
1. Push this repository to GitHub and create a new **Blueprint** or **Web Service** on Render pointing to [`render.yaml`](./render.yaml) (`rootDir: backend`, `startCommand: uvicorn main:app --host 0.0.0.0 --port $PORT`).
2. Set environment secrets in the Render dashboard:
   - `GROQ_API_KEY`
   - `OPENROUTER_API_KEY`
   - `ALLOWED_ORIGINS` = `https://<your-perjury-app>.vercel.app,http://localhost:5173`
   - `ALLOWED_ORIGIN_REGEX` = `^https://.*\.vercel\.app$` (pre-configured in `render.yaml` for Vercel preview URLs)
3. Note: Render's Free tier spins down after 15 minutes of inactivity; the frontend automatically detects cold starts (`"Waking courtroom server..."`), retries `/health` every 4 seconds, and populates Instant Case dockets automatically upon wake-up.

### Frontend on Vercel (`frontend/vercel.json`)
1. Import the repository in Vercel with **Root Directory** set to `frontend`.
2. Add environment variable:
   - `VITE_API_BASE_URL` = `https://<your-perjury-api>.onrender.com`
3. Deploy — [`frontend/vercel.json`](./frontend/vercel.json) rewrites `/benchmark` and SPA routes cleanly to `/index.html`.
4. Verify the live deployment end-to-end before submission:
   ```bash
   python backend/scripts/verify_production.py \
     --backend-url https://<your-perjury-api>.onrender.com \
     --frontend-url https://<your-perjury-app>.vercel.app
   ```
