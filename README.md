# JobPilot

JobPilot is a FastAPI app for job search and study planning. Main currently has the API scaffold, database models, and a configurable LLM client. The app is not yet a complete end-user experience.

## Install

Use Python 3.12. The following commands use a POSIX shell (Linux or macOS).

```sh
git clone https://github.com/Qianyu2021/JobSearchAndTimeManagement.git
cd JobSearchAndTimeManagement
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Configure

```sh
cp .env.example .env
```

The defaults use a local SQLite file. To create the database tables now, run:

```sh
python -c 'from app.db import init_db; init_db(); print("Database tables created")'
```

No API key is needed to start the scaffold or run offline tests. For LLM calls, set `LLM_PROVIDER` to `openai`, `anthropic`, `ollama`, or `openai-compatible`. OpenAI and Anthropic need an API key. Ollama needs a running local server and an installed model. Generic OpenAI-compatible endpoints require both `LLM_BASE_URL` and `LLM_MODEL`; set a key if the endpoint requires one. See [the environment example](.env.example) for defaults and optional settings. Keep `.env` out of Git.

## Run

```sh
uvicorn app.main:app --reload
```

Open [the API docs](http://127.0.0.1:8000/docs). The scaffold also serves [OpenAPI JSON](http://127.0.0.1:8000/openapi.json); the home page and product routes are not on main yet. Stop the server with Ctrl+C.

## Run tests

```sh
ruff check .
pytest -m "not live"
pytest -m live
```

The first two commands match CI. The offline suite uses a fake LLM and mocked HTTP. On current main, `pytest -m live` selects no tests and exits with pytest code 5. The source adapter PR adds marked live Greenhouse and Ashby checks that use the public job boards, not LLM or SerpAPI keys.

## Add a job source

The adapter API is in [the source adapter PR](https://github.com/Qianyu2021/JobSearchAndTimeManagement/pull/4), not on main yet. After it lands:

1. Add an adapter in `app/sources/` using the shared `JobRecord` from `app/sources/base.py`. Its `fetch_jobs(...)` returns a list of records containing title, company, location, URL, description, `posted_date` (an aware UTC datetime or None), `source_type`, and the provider's `source_id`.
2. Follow the existing adapters for bounded requests, a user agent, and typed `SourceError` failures. Use the checked public HTTP client for user-configurable destinations. Keep retries in the pipeline and pass injected test clients only for tests.
3. Add a saved response fixture and mock HTTP in tests. Check mapping, empty results, and provider failures. Register the adapter where the search pipeline dispatches on source type once that pipeline is available.

## Coming in open PRs

Source adapters and scheduled searches, onboarding and authentication, resume tools, planner and skill tracking, and the product pages are being developed in separate pull requests. The instructions above describe main, except where explicitly noted.
