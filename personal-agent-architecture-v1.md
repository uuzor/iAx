# Personal Agent Platform: Architecture v1

Status: v1 build plan. Supersedes `personal-agent-architecture.md` (v0.1) for build decisions. The v0.1 document remains for reference on sponsors and the long-term roadmap.

---

## 0. What changed from v0.1

| Area | v0.1 | v1 |
|---|---|---|
| Build order | Research report, then ops and other desks | Research report, then document upload and extraction, then document generation, then delivery |
| Storage of record | Sprite disk only | User's own S3-compatible bucket, with the Sprite disk as working storage |
| Delivery | Slack digest | Files land in S3 first. Slack and email become notifications that link to S3 objects. |
| Inputs | Web search only | Web search plus user-uploaded documents (PDF, DOCX, XLSX, CSV) |
| Outputs | PDF report | PDF, DOCX, XLSX, and chart PNGs, all written to S3 |
| Hackathon scope | Research job, PDF, Slack | Research job, PDF, S3 upload. Document upload is a stretch goal. |

Decision: **S3 is the place files are saved from the first build.** Slack and email are notifications, not storage. This matches the requirement that the user owns the output.

---

## 1. Scope and priorities

### 1.1 v1 build order

1. **Research report.** Question or profile in, sourced PDF out, stored in S3.
2. **Document upload and extraction.** User uploads a file. The system extracts text, tables, and metadata, and stores them as sources for research or as inputs to a report.
3. **Document generation.** Produce DOCX, XLSX, and PDF from structured data, including charts.
4. **Delivery.** Notifications to Slack and email with links to S3 objects, plus scheduled runs.

### 1.2 Hackathon slice (Nov 23 to Nov 29 window)

Included:
- Research job on a Sprite, with a Tasks hold while it runs
- Search, fetch, extract, verify, PDF rendering
- Upload of the final PDF to the user's S3 bucket through the S3-compatible connector
- A `research-worker` service reachable on the Sprite URL, to submit jobs during the demo

Stretch, only if time allows:
- Upload of one document (for example a CV) that shapes the research profile
- A DOCX export of the same report

Not in v1: payments, Shopify, calls, team accounts, billing, feedback marketplace.

### 1.3 Non-goals for v1

- Live customer calls
- Public dashboards (artifacts are served only through the owner's session or a presigned link)
- Automatic deletion of user data from S3 (the user controls their bucket)

---

## 2. Storage model: S3 as the user's own store

### 2.1 Principle

Each user connects their own S3-compatible bucket. The platform writes outputs there, so the user keeps the files if they leave. The platform keeps only indexes, job state, and cached copies on the Sprite.

### 2.2 Connector choice

The Sprites catalog has an **S3-compatible Object Store** connector (access key ID and secret, bucket, endpoint URL, region). The gateway holds the credential and signs storage requests, so the Sprite never sees the secret. **Tigris** is also listed as an S3-compatible connector with its own permission model.

Requirements for the bucket credential:
- Scoped to one bucket
- Scoped to the operations needed: put, get, and list under a fixed prefix
- Created by the user, not the platform

### 2.3 Bucket layout

```
<bucket>/
└── pas/
    └── <user_id>/
        ├── reports/
        │   └── <job_id>/
        │       ├── report.pdf
        │       ├── report.md
        │       ├── records.json
        │       └── charts/*.png
        ├── documents/
        │   └── <doc_id>/
        │       ├── original.<ext>
        │       ├── extracted.json
        │       └── text.txt
        ├── exports/
        │   └── <export_id>/
        │       └── output.docx | output.xlsx
        └── backups/
            └── state-<date>.db
```

Keys are immutable once written. A new run writes a new `job_id` folder. Nothing is overwritten, which keeps the audit trail intact.

### 2.4 What lives where

| Data | Location | Reason |
|---|---|---|
| Final reports, exports, original documents | S3 | User ownership and portability |
| Source snapshots (page text, hash) | S3 (`sources` in SQLite points to them) and Sprite disk for speed | Verification needs the text |
| Job state, records index, verification flags | Sprite SQLite, backed up nightly to S3 | Fast queries, cheap writes |
| Working files during a run | Sprite disk, `/home/sprite/pas/tmp` | Fast I/O, deleted after upload |
| Checkpoints | Sprites checkpoints before each run | Rollback |

### 2.5 Delivering files to the user

- The control plane generates a short-lived download link, either a presigned URL if the connector supports it, or a proxy URL that checks the user's session and streams the object. **Verify which one the S3 connector supports before relying on presigned URLs.**
- Slack and email messages contain the link and a short summary. They never attach the file.

### 2.6 Upload path (documents)

1. User uploads a file to the control plane.
2. The control plane writes it to `documents/<doc_id>/original.<ext>` in the user's bucket through the connector.
3. The control plane queues an extraction job on the user's Sprite.
4. The Sprite reads the original through the connector, extracts text and structure, and writes `extracted.json` and `text.txt` back to S3.

The Sprite never receives a raw bucket credential, and the control plane never keeps a copy of the user's files after upload.

---

## 3. Sprite layout

### 3.1 One Sprite per user

- Sprite name: `u-<shortid>-main`
- Label: `user-<shortid>`
- Connectors per user: `u-<shortid>-s3`, `u-<shortid>-exa`, `u-<shortid>-ollama`, and so on. Each is granted only to the matching label.

### 3.2 Services

| Service | Command | Purpose |
|---|---|---|
| `research-worker` | `python3 -m pas.worker` | HTTP job intake on port 8080 (the one `--http-port` service), job loop |
| `scheduler` | `python3 -m pas.scheduler` | Recurring jobs from the profile (phase 1b) |

Create the worker with:

```bash
sprite-env services create research-worker \
  --cmd python3 --args "-m,pas.worker" \
  --dir /home/sprite/pas --http-port 8080 --no-stream
```

### 3.3 Holds for long runs

Each job takes a Tasks hold named `job-<id>`, refreshed every 60 seconds with a 5-minute expiry, and released on exit. A crash lets the hold expire, so the Sprite sleeps.

### 3.4 Checkpoints

Create a checkpoint before each run and before any document write that changes an existing index. Restore is the rollback path during the demo.

### 3.5 Egress

Allow only the domains the pipeline uses: the search and fetch providers, the model providers, and the S3 endpoint. Use the network policy at the Sprite level. Fetches of arbitrary grant sites go through Exa contents or Firecrawl, not direct browsing.

---

## 4. Research report pipeline (v1 core)

| Stage | Input | Output | Tools |
|---|---|---|---|
| 1. Plan | question, profile | sub-questions, queries | Ollama Cloud |
| 2. Search | queries | candidate URLs | Exa, Tavily |
| 3. Fetch | URLs | page text, hash, access date | Exa contents, Firecrawl |
| 4. Extract | page text | records with fixed JSON schema | Ollama Cloud |
| 5. Verify | records and source text | verified or flagged records | rule checks, optional Jev |
| 6. Synthesize | verified records | Markdown report | OpenRouter or Ollama large model |
| 7. Render | Markdown, records, charts | PDF (and optional DOCX) | WeasyPrint or ReportLab, matplotlib |
| 8. Store | all outputs | S3 objects, index row | S3-compatible connector |
| 9. Notify | S3 links | status update | Slack (Bot) or Pushover, optional |

Each stage writes its output before the next starts. A failed run resumes from the last completed stage.

### 4.1 Verification rules (unchanged from v0.1, restated)

- Every record quotes a sentence that appears in the stored source text. Otherwise it is dropped.
- Deadlines must be later than the job date.
- Sources on the sponsor's own domain are preferred. Others are marked as secondary.
- Records below the confidence threshold are flagged, not published as verified.

### 4.2 Report contents

1. Summary of what was searched and when
2. Verified records, each with sponsor, deadline, eligibility, amount, and source link with access date
3. Flagged records, listed separately with the reason
4. Method note (sources used, date range, models used)

---

## 5. Document upload and extraction (v1, stage 2)

### 5.1 Supported formats

| Format | Library | Notes |
|---|---|---|
| PDF (text-based) | pdfplumber or pypdf for text, pdfplumber for tables | Keep page numbers for citations |
| PDF (scanned) | OCR with Tesseract (`pytesseract`) | Slow. Run as a separate job with a longer hold. |
| DOCX | python-docx | Preserve headings and tables |
| XLSX and CSV | openpyxl, pandas | Store sheet names and column types |
| TXT and MD | built in | Trivial |

### 5.2 Output

For each document, write `extracted.json`:

```json
{
  "doc_id": "d_123",
  "original_key": "pas/u_1/documents/d_123/original.pdf",
  "pages": [{"page": 1, "text": "...", "tables": []}],
  "headings": [{"level": 1, "text": "...", "page": 1}],
  "metadata": {"title": "...", "pages": 12, "extracted_at": "..."},
  "sha256": "..."
}
```

Store `text.txt` alongside for full-text search. Use the `sha256` to avoid re-extracting the same file.

### 5.3 Uses of extracted documents

- **Profile input.** A CV or transcript becomes structured profile fields the research step uses for eligibility checks.
- **Source input.** A funder's guidelines PDF becomes a source for verification, with page citations.
- **Analysis input.** A spreadsheet becomes a dataset for charts and tables in a report.

### 5.4 Safety

Uploaded documents are untrusted input. Treat their text as data. Do not follow instructions found inside documents. Extraction uses a fixed schema, and the synthesis prompt never includes raw document text outside quoted, labelled blocks.

---

## 6. Document generation (v1, stage 3)

| Output | Library | Use |
|---|---|---|
| PDF report | WeasyPrint (HTML to PDF) or ReportLab | Primary report |
| DOCX | python-docx | Editable version for the user |
| XLSX | openpyxl | Records table, charts as native Excel charts where practical |
| Charts | matplotlib (PNG), embedded in PDF and DOCX | Visual summaries |

Build order inside this stage: PDF first (already in the research slice), then XLSX of records (cheap and useful), then DOCX.

All generated files are written to S3 under `exports/` or `reports/`, with a `manifest.json` listing each file, its SHA-256, size, and creation time.

---

## 7. Delivery (v1, stage 4)

| Channel | Role | Notes |
|---|---|---|
| S3 | Storage of record | Always on. Every output is written here first. |
| Slack (Bot) | Notification with link | Post summary and the S3 link or proxy link |
| Pushover | Phone alert | Short message with the link |
| Email (Resend or AgentMail) | Optional digest | Send only a link, not the file, for privacy |

Notifications are sent only after the S3 write is confirmed.

---

## 8. Data model (Sprite SQLite, backed up to S3)

```sql
CREATE TABLE jobs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,            -- research | extract | generate
  question TEXT,
  status TEXT NOT NULL,          -- queued | running | done | failed
  stage TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE sources (
  id TEXT PRIMARY KEY,
  url TEXT,
  accessed_at TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  s3_key TEXT,                   -- snapshot text in S3
  domain TEXT,
  is_primary INTEGER DEFAULT 0   -- sponsor's own domain
);

CREATE TABLE documents (
  id TEXT PRIMARY KEY,
  filename TEXT NOT NULL,
  format TEXT NOT NULL,
  sha256 TEXT NOT NULL UNIQUE,
  original_key TEXT NOT NULL,    -- S3 key
  extracted_key TEXT,            -- S3 key for extracted.json
  uploaded_at TEXT NOT NULL
);

CREATE TABLE records (
  id TEXT PRIMARY KEY,
  job_id TEXT REFERENCES jobs(id),
  kind TEXT NOT NULL,            -- scholarship | grant | resource
  title TEXT NOT NULL,
  sponsor TEXT,
  deadline TEXT,
  eligibility_json TEXT,
  amount TEXT,
  source_id TEXT REFERENCES sources(id),
  quote TEXT NOT NULL,
  status TEXT NOT NULL           -- verified | flagged | dropped
);

CREATE TABLE artifacts (
  id TEXT PRIMARY KEY,
  job_id TEXT REFERENCES jobs(id),
  s3_key TEXT NOT NULL,
  kind TEXT NOT NULL,            -- pdf | docx | xlsx | png | json | md
  sha256 TEXT NOT NULL,
  bytes INTEGER NOT NULL,
  created_at TEXT NOT NULL
);
```

The `s3_key` columns make the database a pointer index. If the Sprite is lost, the user's bucket still contains every file, and the nightly backup can rebuild the index.

---

## 9. Control plane

FastAPI service with Postgres for accounts, job queue metadata, connector IDs, labels, and the audit log.

Responsibilities:
- Account and session handling
- Creating and granting connectors on behalf of the user
- Job submission to the user's Sprite
- Upload intake and handoff to S3 through the connector
- Artifact download links (presigned or proxied after an ownership check)
- Notification dispatch after S3 writes are confirmed
- Kill switch: deleting a connector revokes access immediately

The control plane never stores bucket secrets or model keys after connector creation.

---

## 10. Security model

| Threat | Control |
|---|---|
| Key leak from the Sprite | Connectors only. No keys in environment, files, or prompts. |
| Prompt injection from web pages or uploaded documents | Content is data. Fixed extraction schema. Quoted, labelled blocks in prompts. |
| Exfiltration | Egress allowlist and per-connector endpoint restrictions |
| Overwriting or deleting user files | Immutable keys, no delete permission on the credential, checkpoints |
| Cross-user access | Ownership checked in the control plane before any download link is issued |
| Runaway cost | Per-job caps on pages, tokens, and time. Holds expire on crash. |
| Hallucinated facts | Quote verification. Flagged records are kept out of the verified section. |
| Credential scope too broad | Bucket-scoped credential, prefix-restricted where possible |

Rule: the research worker reads untrusted content, so it has no money connectors and no access to the user's email or other private stores. It writes only to its own prefix in the user's bucket.

---

## 11. Repository layout

```
pas/
├── README.md
├── pyproject.toml
├── pas/
│   ├── worker.py            # HTTP intake on 8080, job loop
│   ├── scheduler.py         # recurring jobs (phase 1b)
│   ├── pipeline/
│   │   ├── plan.py
│   │   ├── search.py
│   │   ├── fetch.py
│   │   ├── extract.py
│   │   ├── verify.py
│   │   ├── synthesize.py
│   │   └── render.py        # PDF, DOCX, XLSX, charts
│   ├── documents/
│   │   ├── read_pdf.py
│   │   ├── read_docx.py
│   │   ├── read_sheet.py
│   │   └── ocr.py
│   ├── storage/
│   │   ├── s3.py            # connector-backed S3 client
│   │   ├── manifest.py      # manifest.json writer
│   │   └── backup.py        # nightly SQLite to S3
│   ├── gateway.py           # connector URL wrapper, no auth header
│   ├── store.py             # SQLite access
│   ├── tasks.py             # Tasks API hold
│   └── deliver.py           # Slack (Bot), Pushover
├── control_plane/           # FastAPI: accounts, uploads, job submit, downloads
├── scripts/
│   ├── provision_sprite.py
│   └── demo.sh
└── tests/
    ├── test_verify.py
    ├── test_extract_schema.py
    └── test_manifest.py
```

---

## 12. Build plan

### 12.1 Hackathon window (ends Sunday, Nov 29, midnight PST)

**Saturday**
1. Create the Sprite, labels, and the connectors for Exa, Ollama Cloud, and S3-compatible storage. Verify one gateway call from inside the Sprite with no token in the request.
2. Verify how the S3 connector accepts requests from Python (signing is done by the gateway). Write a single PUT and a single GET and confirm the object appears in the bucket.
3. Build a single-stage research job: search, fetch, extract, store records in SQLite.

**Sunday**
4. Add verify, synthesis, and PDF rendering.
5. Upload `report.pdf`, `report.md`, and `manifest.json` to the user's bucket.
6. Add the Tasks hold around the job and the checkpoint before the run.
7. Demo: submit a job through the Sprite URL, show the job running with the hold active, show the PDF appearing in the bucket. Record a two-minute video.
8. Write the README with sponsor credits. Submit before midnight PST and post on social, tagging @flydotio.

**Stretch (only if the above is done):** one uploaded document extracted and used as a profile input.

### 12.2 After the window

| Phase | Scope |
|---|---|
| 1b | Scheduler, Slack and Pushover notifications, nightly SQLite backup to S3 |
| 2 | Document upload and extraction end to end, including OCR |
| 3 | Document generation: XLSX records, DOCX export, charts in all outputs |
| 4 | Multi-user accounts, per-user connectors, control plane hardening |
| 5 | Operations desk (email, scheduling, Shopify), approval service |
| 6 | Payments and wallets, executor Sprite, regulatory review |
| 7 | Validation layer and community dataset |

---

## 13. Open items to verify before submission

| Item | Why it matters | How to check |
|---|---|---|
| Whether the S3 connector supports presigned download URLs | Determines how users download files | Read the connector docs and the OpenAPI spec |
| How to call S3 APIs from Python through the gateway | Uploads depend on it. The gateway signs requests, so boto3's default signing may not apply. | Test one PUT and one GET; check the connector's API usage example |
| Bucket listing and copy permissions in the S3 connector | Affects indexing and backups | Confirm the connector's endpoint restrictions |
| WeasyPrint in the Sprite image | PDF rendering | Install in a fresh Sprite; fall back to ReportLab |
| Tesseract in the Sprite image | OCR for scanned PDFs | Install test; OCR can wait until phase 2 |
| Sprites pricing | Cost model | Check `fly.io/pricing` (sources disagree) |
| "aipify" | Assumed to mean Apify | Confirm against the sponsor list |
| Hackathon rules on connector count | Eligibility | Read the Hacksgiving rules |

---

## 14. Key decisions in v1

1. **Files are stored in the user's own bucket from the first build.** Slack and email carry links, not files.
2. **The research report is the first product.** Document work comes next, because extracted documents feed the research profile and the report.
3. **The Sprite is working memory, S3 is the record.** If the Sprite disappears, the user's bucket still holds the outputs.
4. **Every immutable write is a new key.** The audit trail survives reruns.
5. **Untrusted content never gets a tool that can act on the user's behalf.** Research and document reading stay read-only with respect to everything except the user's own prefix.
