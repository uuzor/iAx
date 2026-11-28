# PAS Architecture Plan (v1 build)

Source docs: `personal-agent-architecture-v1.md` (build decisions),
`personal-agent-architecture.md` (v0.1: sponsors, roadmap reference).
Saved: 2026-11-28. Hackathon window ends Nov 29 midnight PST.

## Goal

Produce a build-ready, scalable architecture plan for PAS covering:
repo structure, shared assets between control plane and Sprite worker,
AI-agent concurrency/threading, and idempotency — so implementation
can start without rework.

## Success Criteria

- One repo layout both planes build from, with a single shared-contracts
  package (no duplicated schemas, key layouts, or gateway logic).
- Concurrency model stated per component (control plane, worker intake,
  pipeline stages, scheduler, heartbeat) with bounds (max jobs, max
  parallel fetches/LLM calls).
- Every pipeline stage and every external side effect (S3 write, Slack
  post, DB row) has an idempotency rule: safe to retry, resume, or
  double-deliver without corruption or duplicate user-visible output.
- Plan fits the hackathon window (ends Nov 29 midnight PST) as Phase 0,
  and scales to multi-user (Phase 1+) without restructuring.

## Approach

Guiding decisions (with rejected alternatives):

1. **Monorepo, three packages.** `pas-common/` (shared), `pas-worker/`
   (Sprite), `control-plane/` (FastAPI). Rejected: separate repos (schema
   drift between planes is the #1 multi-user bug source) and single flat
   `pas/` package (worker would import FastAPI/Postgres deps it never uses
   inside the Sprite; keeps Sprite image small and the security boundary
   visible).
2. **Shared assets = versioned `pas-common` library, not copy-paste or git
   submodules.** Both planes `pip install -e ../pas-common` in dev and pin
   `pas-common==x.y` in the Sprite image. It owns: Pydantic job/record
   schemas, SQLite schema + migrations, S3 key-layout builder, gateway URL
   builder, prompt templates, and the stage state machine. Rejected: shared
   code via HTTP between planes (adds a hop and failure mode on every
   stage) and duplicated models (drifts within days).
3. **Concurrency: asyncio worker, one job at a time in v0, bounded fan-out
   within a stage.** Intake is async HTTP; the job loop runs stages
   sequentially, but fetch/extract fan out with `asyncio.Semaphore` caps
   (e.g. 8 fetches, 4 LLM calls). CPU/blocking calls (PDF render, OCR,
   SQLite writes) go to a bounded threadpool, never the event loop. The
   Tasks heartbeat and scheduler each get their own thread/task, isolated
   from job work so a stuck stage can't kill the hold. Rejected:
   threads-per-stage (harder caps, SQLite-write contention) and multi-job
   parallelism in v0 (doubles idempotency surface; add a job semaphore of
   N>1 only in Phase 1, design already allows it).
4. **Idempotency by construction, three layers.** (a) Deterministic IDs:
   `job-<uuid>`, `record-<sha256(source_url + normalized_title)>`, S3 keys
   immutable per `job_id` (never overwrite, per v1 §2.3). (b) Stage
   checkpoints: each stage commits its output rows + `jobs.stage` in one
   SQLite transaction before the next starts; resume = re-read `stage`,
   skip completed. (c) Outbox for side effects: S3 uploads verified by
   GET-after-PUT + sha256; notifications recorded in a `notifications`
   table before send, so a crash-then-retry never double-posts to Slack.
   Rejected: relying on provider-side idempotency keys alone (not all
   gateway providers support them; ours works even when they don't).

Assumptions (reversible): Python 3.12+, `httpx` async client via gateway,
`aiosqlite` or sync SQLite in threadpool, Pydantic v2 for schemas, `pytest`
+ `pytest-asyncio`. S3 gateway call shape still to be probed (v1 §13 open
item) — the `pas-common.storage` interface hides that so only one adapter
changes when the probe lands.

## Steps

### Step 1 — Repo skeleton + `pas-common` contracts

Tree:

```
pas/                          # repo root
├── README.md                 # demo steps, sponsor credits
├── pyproject.toml            # workspace pins (or per-package + constraints.txt)
├── pas-common/               # THE shared asset: no FastAPI, no Sprite-only deps
│   ├── pyproject.toml        # versioned (0.1.0), pinned by both planes
│   └── pas_common/
│       ├── schemas.py        # Job, Record, Source, Artifact (Pydantic)
│       ├── stages.py         # stage enum + allowed transitions
│       ├── keys.py           # S3 key builder: reports/<job_id>/…, documents/…
│       ├── gateway.py        # gateway URL builder, per-connector paths, NO secrets
│       ├── prompts/          # plan/extract/synthesize templates (versioned files)
│       └── sql/              # schema.sql + migrations/ (v1 §8 tables + notifications)
├── pas-worker/               # Sprite runtime (this is what ships in the image)
│   ├── pyproject.toml        # depends pas-common==x.y
│   └── pas_worker/
│       ├── worker.py         # async HTTP intake :8080 + job loop (one job, v0)
│       ├── scheduler.py      # own task/thread, enqueues from profile
│       ├── pipeline/         # plan/search/fetch/extract/verify/synthesize/render/persist/notify
│       ├── store.py          # SQLite access, single-writer, transactions per stage
│       ├── tasks_hold.py     # heartbeat thread, independent of job task
│       └── storage_s3.py     # S3 adapter behind pas-common interface (probe lands here)
├── control-plane/            # FastAPI + Postgres (accounts, queue meta, uploads, links)
│   ├── pyproject.toml        # depends pas-common==x.y
│   └── app/                  # auth, jobs api, uploads, artifact links, audit
├── scripts/                  # provision_sprite.py, demo.sh, backup_state.py
└── tests/                    # test_verify.py, test_extract_schema.py, test_manifest.py,
                              # test_idempotency.py (resume + double-deliver), test_keys.py
```

Data flow: control plane validates → submits `{job_id, question}` to worker
URL → worker checkpoints stage-by-stage in SQLite → immutable S3 writes →
outbox notification.

### Step 2 — Concurrency implementation (`pas-worker/`)

- Intake: async HTTP server; `POST /jobs` enqueues (bounded `asyncio.Queue`,
  depth 4 in v0), returns `202 + job_id` immediately.
- Job loop: single consumer task in v0 (`MAX_CONCURRENT_JOBS=1`,
  env-raisable later); each stage `await`s completion and commits
  checkpoint tx before advancing.
- In-stage fan-out: `fetch` and `extract` use semaphores (`MAX_FETCH=8`,
  `MAX_LLM=4`); per-call timeouts + 2 retries with jitter; failures
  recorded per-URL, never abort the job.
- Threadpool: `run_in_executor` pool (size 2–4) for ReportLab/WeasyPrint,
  OCR, matplotlib, SQLite writes if sync driver.
- Heartbeat: dedicated thread, PUT `/v1/tasks/job-<id>` every 60s, 5-min
  expiry; started before stage 1, released in `finally`.
- Scheduler: separate service process (per docs §3.2), sleeps between runs,
  submits via same `POST /jobs` intake — one intake path, no special-casing.

### Step 3 — Idempotency implementation (`pas-common/sql`, `pas-worker/store.py`, `pipeline/*`, `control-plane/`)

- Deterministic IDs + unique constraints (`records.id`,
  `documents.sha256`, `artifacts.s3_key`); inserts use
  `INSERT … ON CONFLICT DO NOTHING/UPDATE`, so re-running a stage is a no-op.
- Checkpoint tx per stage: `UPDATE jobs SET stage=…` + stage rows
  atomically; worker boot scans for `status=running` jobs and resumes from
  stored `stage` (crash-safe).
- S3: PUT then GET-and-hash-verify; keys immutable, reruns write new
  `job_id` folders; `manifest.json` (file, sha256, bytes) written last as
  the completion marker — a folder without `manifest.json` is incomplete
  and re-runnable.
- Notifications outbox: `INSERT INTO notifications(job_id, channel,
  status='pending')` → send → `status='sent'`; retry loop only picks
  `pending`; Slack `chat.postMessage` dedupe by stored `ts` response.
- Control plane: `POST /jobs` takes client-supplied `Idempotency-Key`
  header → same key returns existing `job_id` (Postgres unique); artifact
  links are presigned-or-proxy per v1 §2.5 after ownership check; connector
  delete = instant revoke (kill switch).
- Tests: `test_idempotency.py` must cover kill-and-resume mid-pipeline,
  double `POST /jobs` with same key, and double-notify — all assert single
  visible effect.

### Step 4 — Config, logging, validation (all)

- Config: env-only, `pydantic-settings`; no secrets in Sprite env
  (connectors only, per docs); per-job caps (max pages, max tokens, stage
  timeouts) in one `limits.py`.
- Logging: structlog/JSON with `job_id` + `stage` on every line; audit
  trail = SQLite rows + S3 manifest + control-plane audit log.
- CI: `pytest`, `ruff`, `mypy --strict pas-common` (shared package is the
  strictest — it's the contract).

## Validation Plan

- `pytest tests/ -x -q` — must include green `test_idempotency.py` (resume,
  double-submit, double-notify) and `test_verify.py` (quote/deadline rules
  from v1 §4.1).
- Crash-resume drill: `pkill -9` worker mid-fetch → restart → assert job
  resumes at `fetch`, zero duplicate records/S3 objects/Slack posts (the
  highest-risk validation — run it before the demo).
- Concurrency caps check: 20-URL fixture job → assert peak in-flight
  fetches ≤ 8 and LLM calls ≤ 4 (counter in test double).
- Contract check: `python -c "import pas_worker, app"` must both resolve
  `pas_common.__version__` to the same pinned version; `pipdeptree` on
  worker image shows no FastAPI/Postgres.
- E2E demo rehearsal: `scripts/demo.sh` submits one job via Sprite URL →
  PDF + manifest appear in bucket → Slack link works; S3 PUT/GET gateway
  probe (v1 §13) passes first, else everything downstream is blocked.

## Risks / Open Questions

- **S3 gateway call shape (blocker, known from v1 §13).** Mitigation: probe
  one PUT+GET before Step 3; `storage_s3.py` adapter isolates the fix to
  one file.
- **Sprite image libs (WeasyPrint/Tesseract).** Mitigation: ReportLab
  fallback already decided (v1 §4); probe install early Saturday.
- **Clock.** Window ends Nov 29 midnight PST. Cut line: if Sunday noon
  hits, ship research→PDF→S3 without scheduler, Jev, Pinecone (all designed
  as additive stages).
- **Open questions:** S3 presigned vs proxy download (probe decides);
  "aipify" = Apify confirmation; Exa/Tavily demo credits. None block
  starting Steps 1–2.

## Live findings (2026-11-28)

- Sprite `u-demo-main` (label `user-demo`) live; SDK exec verified.
- Provisioned OpenRouter connector `uS82aDvOPT3tT5Wt5GmrFQ`, policy =
  labels `[user-demo]`, endpoints `[/v1/chat/completions, /v1/models]`.
- Paid models return `credits_exhausted` ($0 prepaid), but **`:free` models
  work**: `google/gemma-4-26b-a4b-it:free` replied `SPRITE-OK` from inside
  the Sprite with no auth header. 10 free models available; use free tier
  for plan/extract/synthesize in v0. No Ollama key needed for the demo.
- Search connectors (exa, tavily, firecrawl) are **BYOK-only** (400 on
  provision). Exa key still required from user.
- Tigris needs Pay As You Go upgrade (Free plan excludes extensions):
  https://fly.io/change-plan/victor-ezealor/pay-as-you-go-plan — user
  billing action, then `fly storage create` + S3 connector + PUT/GET probe.
- User added via dashboard (policies set to `user-demo` + endpoint
  allowlists by script): `neon` (oauth, org reachable:
  org-summer-lake-04551186, for control-plane Postgres in phase 1),
  `ollama` (BYOK, tags list works, chat needs credits at ollama.com/plans
  — activates later, v0 stays on OpenRouter :free), `slack_bot` (oauth,
  policy `/chat.postMessage`; gateway path has NO `/api` prefix — fixed in
  `gateway.py` provider `slack_bot`; live post deferred to notify stage).
- Storage = Supabase, proven live: custom_api connector
  `vCWHpY292S8p97jfqNIEtQ` (base `.../storage/v1`, apikey header, policy
  `user-demo` + `/object/*,/bucket*`), bucket `pas-reports` (private).
  Sprite PUT→GET round-trip byte-identical, no credential from Sprite.
  Gateway limit: 8 MB per request. Code: `SupabaseStore` in
  `pas-worker/storage_s3.py` behind the `S3Store` protocol.
- Exa BYOK connector `mqUp2zKDx_JIJJazTV6OrA` live (policy `user-demo`
  + `/search,/contents`): 3 results + 39K chars page text from the Sprite.
  Skill `build-with-exa` v0.3.0 applied: plan emits `objective` per query,
  search sends query+auto+highlights+objective only, fetch uses `/contents`
  with top-level `text:true` for quote verification. (Skill CLI can't
  install into read-only `.agents/skills`; skill content fetched via
  `skills use` instead.)
- All external dependencies for v0 are now live. Remaining: pipeline
  stages, worker deploy to Sprite, demo.
- Sprites lesson: PUT on an existing service ignores `env` changes.
  Env updates require delete + recreate (verified: full 18-var env present
  after recreate, worker healthy). All pre-recreate failures ran on stale
  env (OpenRouter free tier, uncapped concurrency).
- **Re-platform (user decision): fixed chain deleted.** The 9-stage pipeline
  is replaced by a tool registry (`pas_worker/tools/`) + one generic agent
  loop (`agent.py`) used by chat sessions and background task runs. Bots are
  user-created (name, instructions, tool allowlist, model). Jobs are now
  agent task runs with a `task_events` activity stream. UI is React
  (chat/bots/tasks/usage). LLM provider selectable: NVIDIA Build
  (`moonshotai/kimi-k3.1-pro` via custom connector `2us-hBx62q-CXdRq8_WN7Q`)
  or OpenRouter `:free` chain.
