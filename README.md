# PAS — Personal Agent Society

Chat-first agent platform. Built for **Fly.io Hacksgiving 2026** on **Sprites**.

Chat normally: your agent answers directly, searches the live web when
needed, and spins up background research runs that produce verified,
sourced PDF reports. Create custom bots with their own instructions,
personalities, and tool allowlists — like custom Groks.

## Layout

- `pas-common/` — shared contracts: schemas, S3 key layout, gateway URL
  builder, prompts, SQLite schema. Pinned by both planes.
- `pas-worker/` — Sprite runtime: **OpenAI Agents SDK** harness
  (`harness.py`: gateway-native models, tool bindings, streamed runs with
  fallback), tool registry (`tools/`: search, fetch, extract, verify,
  report, render, publish, notify, tasks), conversation/bot/task store,
  SSE chat + bots + tasks API.
- `control-plane/` — FastAPI: users + API keys, per-user Sprite routing,
  ownership enforcement, usage aggregation, serves the React dashboard.
- `web/` — React dashboard (Vite): chat, tasks with activity streams,
  bots, usage. Served by the control plane.
- `scripts/` — `provision_sprite.py` (live), `demo.sh`, `backup_state.py`.
- `architecture.md` — the build plan + live findings from this sprint.

## Demo (2 minutes)

```bash
# 1. Open the dashboard (control plane serves the React build)
python -m app.main  # :8000, then open http://localhost:8000/

# 2. Create an account -> provisions your labeled Sprite, returns API key
# 3. Chat: ask anything; watch tool activity stream inline
# 4. Ask for deep research -> background task runs the agent to a PDF:
#    Supabase bucket pas-reports: pas/<user>/reports/job-.../report.pdf
```

Worker API (Sprite `:8080`): `POST /chats`, `POST /chats/{id}/messages`
(SSE), `POST /bots`, `GET /bots`, `POST /jobs` (background agent run),
`GET /jobs/{id}/events` (activity stream).

## Model routing

LLM provider is env-selectable (`PAS_LLM_PROVIDER`): NVIDIA Build
(`kimi-k3.1-pro`, paid key, reliable) or OpenRouter (`:free` tier with a
7-model fallback chain; rate-limited under sustained load). Search is Exa
(BYOK), storage is Supabase (custom connector), chat history is SQLite.

## Security model

No credential ever enters the Sprite. Every external call goes through a
Sprites Connector (label-bound, endpoint-allowlisted). Bots can only use
their allowlisted tools. Records without a source quote never reach a report.

## Sponsor credits

Fly.io Sprites + Sprites Connectors (NVIDIA via custom connector,
OpenRouter, Exa, Ollama Cloud, Supabase via custom connector, Slack Bot,
Neon). Exa `build-with-exa` skill guided the search integration.
