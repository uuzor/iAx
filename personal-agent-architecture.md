# Personal Agent Platform: Architecture Plan

Working name: **Personal Agent Society (PAS)**
Hackathon: Fly.io Hacksgiving 2026, built on Sprites
Status: v0.1 plan, for the hackathon slice and the next two phases

---

## 0. Summary

PAS gives ordinary people and teams a personal agent that does two kinds of work:

1. **Long, sourced research** that produces verified PDF reports.
2. **Ongoing operations** (email, scheduling, Slack, customer calls, Shopify, and later payments and wallets) with approval gates.

Each user gets an isolated Sprite (a hardware-isolated Linux VM). Every external service is reached through a Sprites Connector, so no API key ever enters a Sprite. A human validation layer lets people opt in to review outputs and earn credits.

**Hacksgiving slice (v0):** one user, one Sprite, a research job that searches, verifies, writes a PDF, and delivers a digest to Slack. It uses Sprites services, Tasks holds, checkpoints, and several sponsor connectors.

---

## 1. Hackathon constraints

| Item | Requirement |
|---|---|
| Build window | Nov 23 to Nov 29, 2026. Code must be written in this window. |
| Runtime | Agent must run on a Sprite. |
| Connectors | At least one Sprites Connector in use. |
| Submission | Form with code link, demo, and short description, before midnight PST on Sunday Nov 29. |
| Social | Post on X, Bluesky, LinkedIn, or Reddit tagging @flydotio. |
| Prizes | $2,500 grand prize, $1,500 second, $1,000 Weird Uncle award. |

**Time remaining:** the build window closes Sunday, Nov 29. Scope v0 to what can be demoed end to end in about a day and a half, with the feedback loop and payments left out.

---

## 2. Product scope

### 2.1 Three desks (product model)

| Desk | User job | Phase |
|---|---|---|
| Research Desk | Ask a question, receive a sourced PDF | v0 (hackathon) |
| Operations Desk | Email, scheduling, Slack, Shopify, calls | Phase 2 |
| Analytics Desk | Upload data, get charts and dashboards | Phase 2 |
| Validation layer | Opt-in human review, credits | Phase 3 |

### 2.2 v0 user story

> "Every morning, research new scholarships that fit my profile, verify each one against its source page, write a short PDF, and send me a Slack summary with the PDF link."

### 2.3 Non-goals for v0

- Payments, wallets, trading (approval and signer infrastructure not yet built)
- Multi-user accounts, teams, billing
- Live customer calls
- Public dashboards (users reach outputs only through the control plane, see section 5.4)

---

## 3. Sponsor and connector map

Connectors are granted per Sprite using label-based access policies. The gateway injects the credential, so the Sprite never holds the key.

| Sponsor or provider | Connector | Role in PAS | Restriction applied in v0 |
|---|---|---|---|
| Ollama Cloud | Ollama Cloud (BYOK) | Cheap model for extraction and classification steps | Allow chat and model-list paths only |
| OpenRouter | OpenRouter (managed or BYOK) | Fallback and synthesis model | Model access only |
| Exa | Exa (BYOK) | Primary web search | Allow `/search`, `/contents` only |
| Tavily | Tavily (community) | Second search source for cross-checking | Allow search and extract |
| Firecrawl | Firecrawl (BYOK) | Scrape JavaScript-heavy grant pages | Allow `/v2/scrape` only |
| Pinecone | Pinecone (BYOK) | Vector memory for dedupe ("already reported this grant?") | Allow query and upsert on one index |
| TypeSafeAI (Jev) | TypeSafeAI (BYOK) | Yes/no eligibility decisions against the user profile | Allow `POST /v1/systemone` only |
| Apify ("aipify" in the brief, assumed to mean Apify) | Apify (BYOK) | Optional scraping actor runs for sites Firecrawl can't reach | Allow named actor runs only; off by default |
| Slack | Slack (Bot) | Deliver the digest and PDF link | Allow `chat.postMessage` only |
| Pushover (community) | Pushover | Optional phone push alert | Allow message endpoint only |
| Resend | Resend | Email delivery in phase 2 | Send only, domain-restricted key |
| Link Agent Payments | Link | Phase 2+ one-time purchases, approval in Link app | Not in v0 |

Items marked "assumed" or "verify" in section 13 need confirmation before submission.

---

## 4. System architecture

```
                 ┌──────────────────────────────────────────────┐
  user ────────► │ Control plane  (FastAPI + Postgres, Python)  │
  (web, Slack)   │  • chat orchestrator (Layer 1)               │
                 │  • job queue, accounts, audit, approvals     │
                 │  • webhook ingress (signed, verified)        │
                 │  • artifact download proxy (auth-checked)    │
                 └───────┬───────────────────────┬──────────────┘
                         │ Sprites REST          │ Sprite URL (org auth)
                         │ (org token, only here)│ job submission
                         ▼                       ▼
 ┌─ Sprite "u-<id>-main" (label: user-<id>) ───────────────────────────┐
 │  service: research-worker   (port 8080, wake-on-request)            │
 │  service: scheduler         (cron-like, holds Task while running)   │
 │  Tasks API: heartbeat "job-<id>" during long runs                   │
 │  pipeline: plan → search → fetch → extract → verify → synthesize    │
 │            → render PDF → deliver                                   │
 │  storage: /home/sprite/pas/{profile.json, state.db, artifacts/}     │
 │  checkpoints before each pipeline run                               │
 │  egress policy: allowlist of provider domains only                  │
 │  NO money connectors, NO private keys                               │
 └──────────────┬──────────────────────────────────────────────────────┘
                │ gateway: https://api.sprites.dev/v1/gateway/<provider>/<conn>/…
                │ (no Authorization header; identity from Sprite)
                ▼
   Ollama · OpenRouter · Exa · Tavily · Firecrawl · Pinecone · Jev
   Slack (Bot) · Pushover · (phase 2: Gmail, Resend, Shopify, Link)

 ┌─ Executor Sprite "exec-<env>" (phase 2; no LLM, no inbound untrusted input)┐
 │  runs only intents carrying a valid, unexpired approval record            │
 │  holds money and commerce connectors with endpoint allowlists             │
 └────────────────────────────────────────────────────────────────────────────┘
```

---

## 5. Sprite layout and control

### 5.1 One Sprite per user, one executor per environment

- Each user gets a Sprite named `u-<shortid>-main`, with the label `user-<shortid>`.
- Connectors are created per user, named `u-<shortid>-<provider>`, and granted only to the matching label. Connector names are the identity within the organization, so the name must be unique per user.
- An executor Sprite (phase 2) holds money-moving connectors. The user's Sprite never has them.

### 5.2 Services

Use `sprite-env services create` so processes survive cold boots:

| Service | Command | Notes |
|---|---|---|
| `research-worker` | `python3 -m pas.worker` | Accepts job submissions over HTTP on port 8080, the only HTTP service |
| `scheduler` | `python3 -m pas.scheduler` | Wakes daily, enqueues profile-based research jobs |

Only one service can hold `--http-port`, so `research-worker` gets it. The scheduler starts on boot and sleeps between runs.

### 5.3 Long-running holds

A research job can run for tens of minutes. The worker takes a Tasks hold for each job, `job-<id>`, and refreshes it on a heartbeat (for example every 60 seconds with a 5-minute expiry). It deletes the hold on exit. A crash lets the hold expire, so the Sprite sleeps again.

### 5.4 Serving artifacts to users

Sprite URLs default to org-only auth. Making them public would expose user files. So:

1. The user requests `/artifacts/<id>` from the control plane.
2. The control plane checks the user's session and ownership.
3. It reads the file from the Sprite via the filesystem API and streams it back.

This keeps the Sprite private and centralizes access control.

### 5.5 Checkpoints

Create a checkpoint before each pipeline run. If a run goes wrong, roll back to the last checkpoint. Checkpoints also support resume-on-failure for stages.

### 5.6 Egress

Apply a network policy that allows only the provider domains the pipeline needs, plus whatever default package domains the image requires. Research fetches are the hard case: arbitrary grant sites are unknown in advance. Resolve this by having fetches go through Firecrawl or Exa contents, which already retrieve page text, so the Sprite does not browse the open web directly.

---

## 6. Agent runtime and layers

### 6.1 Layer 1: chat (control plane)

- Lives in the control plane, always on, cheap.
- Handles quick questions, plan confirmation, and job status.
- Creates jobs and submits them to the user's Sprite. It never executes research itself.

### 6.2 Layer 2: autonomous (Sprite)

- The worker pulls queued jobs and runs pipelines.
- The scheduler creates recurring jobs from the profile.
- Results are written to `artifacts/` and `state.db`, then delivered.

### 6.3 Model routing

| Step | Model route | Reason |
|---|---|---|
| Plan, extract, classify | Ollama Cloud (cheap) | High volume, low stakes |
| Eligibility yes/no | TypeSafeAI Jev | Built for decision questions with confidence scores |
| Synthesis | OpenRouter or Ollama large model | Quality matters for the final report |
| Fallback | OpenRouter managed | Provider outage protection |

---

## 7. Research pipeline

Each job moves through six stages. Each stage writes its output to `state.db` before the next starts, so a failure resumes from the last good stage.

| Stage | Input | Output | Tools |
|---|---|---|---|
| 1. Plan | profile, question | sub-questions, search queries | Ollama |
| 2. Search | queries | candidate URLs with snippets | Exa, Tavily |
| 3. Fetch | URLs | page text, access date, hash | Exa contents, Firecrawl |
| 4. Extract | page text | structured records (title, sponsor, deadline, eligibility, amount, source URL) | Ollama |
| 5. Verify | records | records confirmed against the source text, plus eligibility decisions | Jev, rule checks |
| 6. Synthesize and render | verified records | Markdown, then PDF | OpenRouter, WeasyPrint or ReportLab |

### 7.1 Verification rules

- Every record must quote its source sentence. A record without a matching sentence in the stored page text is dropped.
- Deadlines must be in the future relative to the job date.
- Each record is checked against Pinecone for prior reports. Duplicates update the existing record rather than adding a new one.
- Eligibility is decided by Jev, with the decision and confidence stored. Low-confidence results are flagged, not dropped.

### 7.2 PDF rendering

- **WeasyPrint** renders HTML to PDF with good typography. It needs system libraries. Verify that the Sprite image supports it.
- **ReportLab** is pure Python and simpler to install. Use it if WeasyPrint fails in the Sprite image.

Charts come from matplotlib, saved as PNG and embedded.

---

## 8. Data model (state.db, SQLite)

```sql
CREATE TABLE jobs (
  id TEXT PRIMARY KEY,
  question TEXT NOT NULL,
  status TEXT NOT NULL,            -- queued | running | done | failed
  stage TEXT,                      -- plan | search | fetch | extract | verify | synthesize | render
  created_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE sources (
  id TEXT PRIMARY KEY,
  url TEXT NOT NULL,
  accessed_at TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  text TEXT NOT NULL               -- stored page text, for quote verification
);

CREATE TABLE records (
  id TEXT PRIMARY KEY,
  job_id TEXT REFERENCES jobs(id),
  kind TEXT NOT NULL,              -- scholarship | grant | resource
  title TEXT NOT NULL,
  sponsor TEXT,
  deadline TEXT,
  eligibility_json TEXT,
  amount TEXT,
  source_id TEXT REFERENCES sources(id),
  quote TEXT NOT NULL,             -- verified sentence from the source
  eligibility_decision TEXT,       -- yes | no | unknown
  eligibility_confidence REAL,
  status TEXT NOT NULL,            -- verified | flagged | dropped
  user_feedback INTEGER            -- +1 | -1 | NULL (for phase 3)
);

CREATE TABLE artifacts (
  id TEXT PRIMARY KEY,
  job_id TEXT REFERENCES jobs(id),
  path TEXT NOT NULL,
  kind TEXT NOT NULL,              -- markdown | pdf | png
  created_at TEXT NOT NULL
);
```

The `quote` and `source_id` columns are what make the verify stage auditable.

---

## 9. Security model

### 9.1 Threats and controls

| Threat | Control |
|---|---|
| Credential leak from the Sprite | Connectors only. No keys in environment, files, or prompts. |
| Prompt injection from fetched pages | Pages are data. The pipeline never executes instructions from page text. Extraction uses a fixed schema. |
| Outbound exfiltration | Egress allowlist. Gateway endpoint allowlists per connector. |
| Over-broad connector access | Per-user labels. Endpoint allowlists. Delete connector to revoke instantly. |
| Hallucinated facts in reports | Quote-based verification. Dropped or flagged records. Reports show sources and access dates. |
| Wrong deadlines | Deadline checks against job date. Records carry last-verified date. |
| Runaway cost | Per-job token and time caps. Stage timeouts. Hold expiry on crash. |
| Cross-user access | Control plane checks ownership before serving any artifact. |

### 9.2 The rule that governs the architecture

Never give one Sprite all three of: private data access, exposure to untrusted input, and outbound actions that cost money or change external state. The research worker reads untrusted web content, so it gets no money connectors and no write access to user email or stores. Phase 2 money actions run on the executor Sprite only, after approval.

### 9.3 Items that need explicit user consent

- Any connector that can send messages on the user's behalf (Slack user, Resend, Gmail).
- Any connector that can read financial data (Era, Stripe read).
- Any payment action (Link, Stripe, PayPal, Shopify orders).

---

## 10. Cost model

Sprite compute is a small share of the cost. The main drivers are model tokens and search or scrape credits.

| Item | Driver | Control |
|---|---|---|
| Sprite compute | Active CPU and memory during jobs | Idle Sprites warm and stop billing. Holds only during jobs. |
| Model tokens | Extraction over many pages | Cheap model for extract. Cap pages per job. |
| Search and scrape | Credits per call | Cap searches per job. Cache fetched pages by hash. |
| Pinecone | Index size and operations | One index. Upsert only verified records. |
| Jev | Decision calls | Only for records that pass extraction. |

Pricing for Sprites is inconsistent across sources. Check `fly.io/pricing` before using any figure in a pitch.

---

## 11. Repository layout

```
pas/
├── README.md                  # demo steps and sponsor credits
├── pyproject.toml
├── pas/
│   ├── worker.py              # HTTP job intake (port 8080), job loop
│   ├── scheduler.py           # daily profile runs
│   ├── pipeline/
│   │   ├── plan.py
│   │   ├── search.py          # Exa, Tavily via gateway
│   │   ├── fetch.py           # Exa contents, Firecrawl via gateway
│   │   ├── extract.py         # Ollama via gateway, fixed JSON schema
│   │   ├── verify.py          # quote check, deadline check, Jev decisions
│   │   ├── synthesize.py      # OpenRouter via gateway
│   │   └── render.py          # PDF via WeasyPrint or ReportLab
│   ├── gateway.py             # thin wrapper: base URL per connector, no auth header
│   ├── store.py               # SQLite access
│   ├── tasks.py               # Tasks API heartbeat (unix socket)
│   └── deliver.py             # Slack (Bot) and Pushover
├── control_plane/             # FastAPI: chat, job submit, artifact proxy
├── scripts/
│   ├── provision_sprite.py    # create Sprite, labels, connectors, policies
│   └── demo.sh
└── tests/
    ├── test_verify.py         # quote and deadline rules
    └── test_extract_schema.py
```

---

## 12. Build plan

Today is Saturday, Nov 28. The window closes Sunday, Nov 29 at midnight PST. That leaves about a day and a half, so the plan is deliberately narrow.

### Saturday (today)

1. Create the Sprite, the labels, and the connectors for Exa, Ollama, and Slack (Bot). Grant access by label. Verify one gateway call from inside the Sprite with no token in the request.
2. Write the job intake (`worker.py`) and a single-stage pipeline: search, fetch, extract, record in `state.db`.
3. Register the `research-worker` service with `--http-port 8080`. Submit one job from your laptop through the Sprite URL.

Checkpoint: one question in, a list of verified records out, all stored with source quotes.

### Sunday

4. Add verify (quote and deadline rules), synthesis, and PDF rendering.
5. Add the Tasks heartbeat around the job.
6. Deliver the PDF link and summary to Slack (Bot).
7. Record a 2-minute demo. Write the README with sponsor credits and the approach.
8. Submit the form before midnight PST. Post on social and tag @flydotio.

### Stretch, only if time remains

- Pinecone dedupe across jobs.
- Jev eligibility decisions in verify.
- Daily scheduler.

### Cut for v0

Payments, wallets, Shopify, calls, multi-user accounts, billing, the feedback marketplace.

---

## 13. Open items to verify before submission

| Item | Why it matters | How to check |
|---|---|---|
| Sprites request body for creating a Sprite with labels | Provisioning depends on it | Read `api.sprites.dev/openapi.json` |
| Sprites rates (CPU, memory) | Pitch and cost model | Check `fly.io/pricing`; sources disagree |
| "aipify" | Brief said this sponsor; assumed to be Apify | Confirm the name against the sponsor list |
| WeasyPrint in the Sprite image | PDF rendering | Test installing it in a fresh Sprite; fall back to ReportLab |
| Block-list field name in connector policy | Endpoint restrictions | Confirm `blocked_endpoints` in the OpenAPI spec |
| Hackathon rules on connector count and sponsor use | Eligibility | Read the Hacksgiving page and rules |
| Exa and Tavily credits for the demo | Demo must run end to end | Check balances before the demo |

---

## 14. After Hacksgiving

| Phase | Scope | Key dependencies |
|---|---|---|
| Phase 1 | Multi-user provisioning, per-user Sprites and connectors, control plane accounts | Sprites provisioning API |
| Phase 2 | Operations Desk: email triage with approvals (Resend, Gmail), scheduling, Slack, Shopify (store-scoped, no refunds), Analytics Desk | Approval service, executor Sprite |
| Phase 2b | Payments and wallets via Link, restricted Stripe and PayPal, blockchain via user-signed transactions only | Signer design, regulatory review |
| Phase 3 | Validation layer: opt-in reviewers, credits, peer review of reports | Reviewer pool, reputation rules |
| Phase 3b | Community dataset: verified findings, submission and voting, credits | Verification at scale, anti-gaming |
| Phase 4 | Family and friends shared chat, gifting | Consent and privacy design for contacts |

---

## 15. Key API calls

### 15.1 Connector creation (control plane, Python)

```python
import httpx

API = "https://api.sprites.dev"

def add_key_connector(org_token: str, provider: str, api_key: str, user_label: str) -> dict:
    r = httpx.post(
        f"{API}/v1/oauth/connections/api_key",
        headers={"Authorization": f"Bearer {org_token}"},
        json={
            "provider": provider,
            "api_key": api_key,
            "access_policy": {"sprite_labels": [user_label]},
        },
        timeout=30,
    )
    r.raise_for_status()
    return r.json()
```

Store the returned connection ID. Do not store the API key.

### 15.2 Gateway call from inside a Sprite (no token)

```python
import httpx

def search_exa(conn_id: str, query: str) -> dict:
    url = f"https://api.sprites.dev/v1/gateway/exa/{conn_id}/search"
    r = httpx.post(url, json={"query": query, "numResults": 10}, timeout=60)
    r.raise_for_status()
    return r.json()
```

Verify the Exa request body against Exa's current docs before relying on it.

### 15.3 Holding the Sprite during a job

```python
import socket, json, threading, time

SOCK = "/.sprite/api.sock"

def _api(method: str, path: str, body: dict | None = None) -> None:
    payload = json.dumps(body).encode() if body is not None else b""
    req = (
        f"{method} {path} HTTP/1.1\r\nHost: sprite\r\n"
        f"Content-Type: application/json\r\nContent-Length: {len(payload)}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode() + payload
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.connect(SOCK)
        s.sendall(req)
        s.recv(4096)

def hold(job_id: str, interval: int = 60):
    name = f"job-{job_id}"
    _api("POST", "/v1/tasks", {"name": name, "expire": "5m"})
    stop = threading.Event()
    def beat():
        while not stop.wait(interval):
            _api("PUT", f"/v1/tasks/{name}", {"expire": "5m"})
    threading.Thread(target=beat, daemon=True).start()
    return stop, name

def release(stop, name):
    stop.set()
    _api("DELETE", f"/v1/tasks/{name}")
```

The raw socket call is a sketch. Use `sprite-env curl` if it's available in your image, which the docs show as the simpler form.

### 15.4 Registering the worker service

```bash
sprite-env services create research-worker \
  --cmd python3 --args "-m,pas.worker" \
  --dir /home/sprite/pas --http-port 8080 --no-stream
```

---

## 16. Key decisions

1. **Sprites own execution, the control plane owns identity and access.** Users never get direct Sprite URLs.
2. **Connectors own every credential.** No key enters a Sprite, which keeps the security story simple to demo and to audit.
3. **Verification is a gate, not a nice-to-have.** Records without a source quote never reach the report.
4. **Money is isolated from reading.** The worker that reads the web has no path to money.
5. **Ship one desk first.** The Research Desk is the demo, the product's clearest value, and the piece that fits the hackathon window.
