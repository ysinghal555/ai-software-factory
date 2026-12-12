# Architecture — <Product name>

## Overview
<one paragraph: what is built, chosen stack and why it is the simplest justified choice;
 follow the existing repository's conventions if there is one>

## Components
| Component | Responsibility | Files |
|-----------|----------------|-------|
| API       | ...            | app/main.py, app/api/... |
| Frontend  | ...            | app/static/index.html, app/static/app.js |

## Interfaces
<every endpoint: method, path, request, response, errors. The frontend calls these with
 RELATIVE URLs (fetch('/api/...')) - never a hard-coded host or port.>

## Data
<models, storage, retention>

## Error Handling
<validation errors, upstream failures, what the user sees>

## Security
<input validation, XSS (no innerHTML with user data), secrets via env vars only, CORS>

## Testing Strategy
- Unit tests: tests/ (pytest) - one or more per acceptance criterion
- API/integration tests: tests/qa/
- Browser e2e tests: e2e/ (pytest + Playwright, APP_BASE_URL) for every UI workflow
- Factory checks: static UI wiring check + browser crawl of every control

## Run Instructions
- Install: `pip install -r requirements.txt`
- Start: see factory.json (`{python} -m uvicorn app.main:app --host 127.0.0.1 --port {port}`)
- Health: `/api/health`
