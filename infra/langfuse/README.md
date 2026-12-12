# Local Langfuse (tracing for the AI Software Factory)

Self-hosted Langfuse v3 stack (web, worker, Postgres, ClickHouse, Redis, MinIO), from the
official `docker-compose.yml`. UI: http://localhost:3000

## Secrets
All secrets live in env files that are **gitignored** (`infra/langfuse/*.env`):

- `.env` holds the server secrets and the headless-init values, including the project API keys and the admin login.
  Docker Compose reads it automatically.
- `factory-client.env` holds only what the factory needs: `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`.

To regenerate them, delete both files, re-run the generator, then delete the Docker volumes. Headless init only runs on a fresh database.

## Ports
`docker-compose.override.yml` removes the host ports for Postgres, Redis and ClickHouse.
They are only reached over the compose network. Port 5432 is in a Windows reserved range on
this machine, and removing the ports keeps the datastores private. Exposed ports: **3000** (UI/API) and 9090 (MinIO media).

## Reading traces
- UI: http://localhost:3000 → project `ai-software-factory` → Tracing. The session id is the factory project id.
- API (v4): `GET /api/public/v2/observations?limit=50&fields=core,basic,usage,model`, using basic auth `pk:sk`.

## Start / stop
```powershell
cd infra/langfuse
docker compose -p langfuse up -d      # start
docker compose -p langfuse down       # stop (data kept in volumes)
```
Headless init creates the following on first start:

- organization `AI Software Factory`
- project `ai-software-factory`
- the API keys
- the admin user `admin@factory.local`

The admin password is `LANGFUSE_INIT_USER_PASSWORD` in `.env`.

## Use from the factory
Load the client env into the shell that runs the factory. It is never written into code or config:
```powershell
Get-Content infra/langfuse/factory-client.env | ForEach-Object {
  if ($_ -match '^([^#=]+)=(.*)$') { Set-Item "env:$($matches[1])" $matches[2] } }
python factory/observability/tracing.py smoke-test   # sends a trace; check the UI
```
`factory/observability/tracing.py` sends **OpenTelemetry OTLP/HTTP JSON** to
`POST /api/public/otel/v1/traces`. Langfuse v4 runs in `events_only` mode and only accepts
traces over OTLP: the legacy `/api/public/ingestion` endpoint takes scores only. The client sends:

- one **trace** per project, with an id derived from the project id so that resumes join the same trace;
- one **span** per phase, task, test run, review or gate;
- one **generation** per LLM step, carrying the model and token usage.

It is a no-op when the env vars are missing. It never raises and uses a 5 s timeout.
