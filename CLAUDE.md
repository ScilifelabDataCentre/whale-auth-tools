# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A token-protected FastAPI service for the SciLifeLab OpenLLM deployment (beside Open WebUI). It does two things: issues/verifies signed ALTCHA v2 proof-of-work challenges, and stores a service-access questionnaire in its own SQLite database. It deliberately does **not** create Open WebUI users, send Slack invites, or touch Open WebUI's database. Its API caller is the Open WebUI deployment (SciLifeLab fork, `openllm` namespace, deployed by the `openllm-charts` repo), through two Open WebUI Event Functions: `altcha_browser_gate`, which serves a service-wide ALTCHA challenge to every incoming browser via an NGINX sidecar, and `registration_questionnaire`, which submits answers during new-account registration. Changes to the `/api/v1/altcha/*` contract therefore affect all access to OpenLLM, not just signup. A separate Streamlit dashboard browses submissions and lets Open WebUI admins approve pending accounts (role `pending` → `user`) through Open WebUI's API, using the admin's own session. See `docs/architecture/component-diagram.md`; when a change alters components or how they connect, update it with the `update-component-diagram` skill.

## Commands

Python 3.11+, project venv in `.venv`.

```sh
pip install -e '.[dev,dashboard]'
python -m pytest                                  # all tests (testpaths=tests, -q)
python -m pytest tests/test_app.py::test_api_routes_require_a_token   # single test
uvicorn whale_auth_tools.app:app --reload --port 8080   # needs the 3 secrets in env (see .env.example)
whale-auth-tools generate-altcha-secrets
DATABASE_PATH=./data/questionnaires.sqlite3 whale-auth-tools dashboard   # extra args go to `streamlit run`
docker compose up --build                         # API :8080 + dashboard 127.0.0.1:8501
helm lint charts/whale-auth-tools
```

## Architecture

- `app.py` — `create_app(settings)` factory; all routes are defined inside it as closures over `runtime_settings`. Tests build isolated apps by passing a `Settings(...)` (with `ALTCHA_COST=1` and a `tmp_path` DB) to `create_app` and using `TestClient` as a context manager so the lifespan runs. The module-level `app = create_app()` is what uvicorn loads.
- Lifespan validates the three required secrets (`WHALE_AUTH_API_TOKEN`, `ALTCHA_HMAC_SECRET`, `ALTCHA_HMAC_KEY_SECRET` — no dev defaults by design) and initialises the store on `app.state.store`. `/readyz` reports ready only once that exists.
- `security.py` — every `/api/v1/...` route depends on the bearer-token guard (constant-time compare). Only `/healthz` and `/readyz` are public.
- `models.py` — the questionnaire. Enums (`Position`, `SciLifeLabAffiliation`, `PlannedUse`) are the single source of truth for choices; `questionnaire_schema()` derives the schema endpoint from them. JSON uses camelCase aliases; `extra="forbid"`. Conditional rules (selecting "Other" requires the matching `*Other` text; `addToSlack` requires `contactEmail`) live in the `model_validator`. `altchaPayload` is excluded from storage.
- `store.py` — SQLite, one table, row = `(id, submitted_at, response_json)`. Answers are stored as a JSON blob, so adding/changing questionnaire fields needs no migration but old rows must still validate against `StoredSubmission` (`extra="forbid"`). Short-lived connections per call, WAL mode.
- `dashboard.py` — Streamlit; data source is the API (`WHALE_AUTH_API_URL` + token, max 500 rows = API list cap) or a local SQLite file. When `WHALE_AUTH_API_URL` is set the source is locked so viewers can't redirect the token. Access control via `open_webui_auth.py` (kept Streamlit-free for unit tests): reads Open WebUI's `token` cookie, calls Open WebUI `GET /api/v1/auths/`, admits only `role == admin`, and fails closed if Open WebUI is unreachable. `open_webui_users.py` (also Streamlit-free) does the account lookup and approval with that admin token. Submissions link to accounts via the `registration_questionnaire` Function (in the `openllm-setup` repo), which sends the account email as `contactEmail` and stores the submission ID in the user's `info.scilifelab_questionnaire`; an approval requires the account to still be `pending` and that stored ID to match.

## Deployment constraints

- SQLite on a ReadWriteOnce PVC means **single replica only**; the chart uses `strategy: Recreate` for that reason. Don't raise `replicaCount` or switch to RollingUpdate without moving to a managed DB.
- The Helm chart (`charts/whale-auth-tools`) never creates secrets; it references an existing Secret with keys `api-token`, `hmac-secret`, `hmac-key-secret`. Exposure is via Gateway API `HTTPRoute` (not Ingress). The dashboard is a separate Deployment served under `/whale-dashboard/` on Open WebUI's hostname, optionally IP-restricted with an NGINX Gateway Fabric `SnippetsFilter`; the chart refuses to render the dashboard route without `dashboard.openWebUI.url`. Default `values.yaml` targets the production OpenLLM deployment (`openllm` namespace).
- Questionnaire answers are personal data — never log submission contents or ALTCHA payloads.

## Releases

Three versions must stay in sync: `pyproject.toml` `version` == `Chart.yaml` `appVersion` (image, tag `v<version>`) and `Chart.yaml` `version` (chart, tag `helm-v<version>`). CI fails on mismatch. The `v*` tag must be pushed and its image published **before** the `helm-v*` tag, since the chart pulls the image for its `appVersion`. Use the `/sync-versions` skill (`python3 .claude/skills/sync-versions/scripts/versions.py`) to bump/check and the `/release` skill to tag and publish.

Other CI: cspell spelling check (`.config/cspell`, add project words to `custom-dicts/project-specific-words.txt`) and lychee link checking on Markdown.
