# Ringent - Project Overview

Ringent is a voice AI platform for building and deploying conversational AI agents with telephony and WebRTC support.

## Project Structure

```
ringent/
├── api/              # Backend - FastAPI application
├── ui/               # Frontend - Next.js application
├── scripts/          # Helper scripts for local development
├── docs/             # Mintlify documentation
├── pipecat/          # Pipecat framework (git submodule)
├── docker-compose.yaml       # Production/OSS deployment
├── docker-compose-local.yaml # Local development services
```

## Tech Stack

- **Backend**: Python with FastAPI
- **Frontend**: Next.js 15 with React 19, TypeScript, Tailwind CSS
- **Database**: PostgreSQL with SQLAlchemy (async)
- **Cache/Queue**: Redis with ARQ for background tasks
- **Storage**: MinIO (S3-compatible) for audio files

## Documentation is part of every change

Every change that alters behaviour, an endpoint, a table, a setting, a price, a page or a deployment step must update the documents in the same change:

- Edit the original document: `architecture/` (design), `PRODUCTION_CHECKLIST.md` (anything left open), `DEVELOPER_GUIDE.md`, `docs/` (customer docs) or the README next to the code.
- Then run `python3 scripts/docs_hub/build.py`. It rebuilds `ringent-documents/` (all documents in one tree, plus pages generated from the code: routes, modules, tables, migrations, environment variables, pages). `python3 scripts/docs_hub/build.py --check` and `api/tests/test_docs_hub.py` fail when the hub is stale or a new document is not mapped (add it to `FILE_MAP`, `TREE_MAP` or `EXCLUDED` in the script).
- Never edit files inside `ringent-documents/` by hand; they are copies and generated pages.

## Local Development

Contributor setup and service startup are documented in `docs/contribution/setup.mdx`.

## Environment Configuration

- `api/.env` - Backend environment variables. Source this when running repo-owned backend scripts against the dev DB (e.g. `python -m scripts.dump_docs_openapi`).
- `api/.env.test` - Test-only environment variables. Source this when running pytest so tests hit the test DB and never the dev/prod credentials in `api/.env`.
- `ui/.env` - Frontend environment variables

Typical invocation:

```bash
# Tests
source venv/bin/activate && set -a && source api/.env.test && set +a && python -m pytest api/tests/...

# Backend scripts
source venv/bin/activate && set -a && source api/.env && set +a && python -m scripts.dump_docs_openapi
```
