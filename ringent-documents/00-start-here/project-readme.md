# Ringent

**AI voice agents that call, listen and talk for your business — in Hindi,
Hinglish, English and more.**

Ringent lets businesses build phone and web voice agents with a visual
workflow builder: describe what the agent should do, test it in the browser,
then connect a phone number for inbound and outbound calls.

## Features

- **Agent builder** — visual workflow editor (start, agent, end and global
  nodes), tools, variable extraction, call dispositions and QA.
- **Describe-to-agent** — write a use case, get a ready-to-edit agent drafted by
  your own LLM.
- **Any model** — bring your own keys for LLMs (Groq, OpenAI, Gemini, Azure,
  OpenRouter, Sarvam, …), transcribers (Deepgram, Sarvam, …) and voices
  (Sarvam, ElevenLabs, Cartesia, Deepgram, …), or use a speech-to-speech model.
- **Hindi-first defaults** — Groq LLM, Sarvam Bulbul voices, Deepgram
  multilingual transcription.
- **Telephony** — Twilio, Plivo, Exotel, Vobiz, Telnyx, Vonage, Cloudonix,
  Asterisk ARI; campaigns for outbound calling.
- **Knowledge base** — upload PDFs, Word and text files; processed in-house with
  Docling and searched with pgvector.
- **Billing** — prepaid wallets, per-second call charging, Razorpay top-ups.
- **Developer API** — API keys, REST API, Python/TypeScript SDKs, MCP server,
  website embed widget.

## Architecture

| Component | Stack |
|---|---|
| `ui/` | Next.js 15, React 19, Tailwind |
| `api/` | FastAPI, SQLAlchemy (async), ARQ workers |
| `pipecat/` | Voice pipeline (git submodule, `eryon-ai/pipecat`) |
| Data | PostgreSQL + pgvector, Redis, MinIO / S3 |

Full design (HLD, LLD, data model, call sequences, deployment, security, reliability) with diagrams: [`architecture/`](architecture/README.md).

## Local development

Requirements: Docker Desktop and VS Code with the Dev Containers extension.

1. Clone with submodules:
   ```bash
   git clone --recurse-submodules https://github.com/eryon-ai/ringent.git
   ```
2. Open the folder in VS Code → **Dev Containers: Reopen in Container**.
3. In the container terminal start the backend:
   ```bash
   bash scripts/start_services_dev.sh
   ```
4. In a second terminal start the UI:
   ```bash
   cd ui && npm run dev -- --hostname 0.0.0.0
   ```
5. Open http://localhost:3000, sign up, and add your model keys under
   **Models**.

Without a dev container (macOS or Linux with Docker, a `venv` and `ui/node_modules` already set up): `./start.sh` starts the containers, runs migrations,
starts the backend and serves a fresh UI build on http://localhost:3100 (`./start.sh --no-build` reuses the last build); `./stop.sh` stops everything.

Full guide: [`docs/contribution/setup.mdx`](docs/contribution/setup.mdx).

## Configuration

- Backend: `api/.env` (template `api/.env.example`)
- Frontend: `ui/.env` (template `ui/.env.example`)
- Billing and Razorpay: [`docs/configurations/billing.mdx`](docs/configurations/billing.mdx)
- All variables: [`docs/developer/environment-variables.mdx`](docs/developer/environment-variables.mdx)

## Deployment

Docker Compose (`docker-compose.yaml`) and a Helm chart
(`deploy/helm/ringent`) are included. See [`docs/deployment`](docs/deployment).
Container images are published to `ghcr.io/eryon-ai/` by
`.github/workflows/docker-image.yml`.

## License and attribution

Ringent is built on [Dograh](https://github.com/dograh-hq/dograh), released
under the BSD 2-Clause License. The original copyright notice is retained in
[`LICENSE`](LICENSE) as the license requires.
