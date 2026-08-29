# Developing S3X

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python app.py --debug          # http://127.0.0.1:5000
```

No frontend build exists or is needed — edit files under `s3x/static/` and
`s3x/templates/` and refresh the browser.

## Tests

```bash
python -m pytest tests/ -q
```

The suite (95+ tests) runs entirely offline: AWS wrappers are exercised with
`botocore.stub.Stubber`, services with fakes/monkeypatching, routes through the
Flask test client, and each test gets an isolated SQLite database via the
`tmp_env` fixture (which resets the config/db/session/job-engine singletons).

## Code layout rules

- **aws/** modules stay thin: shape the boto3 response, never add business
  logic. Always return `AwsResult` via `errors.aws_call`.
- **services/** own logic and are UI-agnostic — anything added here is
  automatically available to both web and CLI.
- **routes/** validate input, call a service, serialize. Destructive endpoints
  must implement dry-run + `confirm` and write to the audit log.
- Long-running work is a **job**: write a handler taking `JobContext`, register
  it in `services/handlers.py`, submit via `engine.submit(kind, …)`. Call
  `ctx.checkpoint()` between work units so cancel/pause work.

## Adding a page

1. Template in `s3x/templates/<name>.html` extending `base.html`
   (`page_vars` block passes server params to `window.S3X_PAGE`).
2. Route in `s3x/routes/pages.py` (add to `NAV` for the sidebar).
3. Page logic in `s3x/static/js/pages/<name>.js` using the `S3X` runtime
   helpers (`api`, `modal`, `drawer`, `toast`, `watchJob`, `skeleton`,
   `emptyState`, `errorState`) and `Charts` for SVG charts.
4. JSON endpoints in the appropriate `api_*.py` blueprint.

## Conventions

- Python: type hints, module docstrings, no side effects at import time
  (singletons are created lazily so tests can reset them).
- Frontend: no external dependencies, escape everything with `esc()`,
  never block on fetches without a skeleton/empty/error state.
- Never log or store credentials; mark all cost output as estimates.
