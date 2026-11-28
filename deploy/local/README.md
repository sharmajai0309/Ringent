# Running Ringent on the office laptop

This is how the Ringent test/demo server runs on a Windows laptop, how code
gets from GitHub to it, and how to look after it. Read this before pushing to
`main`: **every push to `main` is deployed to the laptop automatically.**

- [The big picture](#the-big-picture)
- [What's on the laptop](#whats-on-the-laptop)
- [CI/CD: from a push to a running app](#cicd-from-a-push-to-a-running-app)
- [GitHub Actions workflows](#github-actions-workflows)
- [Company approval and the super admin](#company-approval-and-the-super-admin)
- [Day-to-day commands](#day-to-day-commands)
- [Backups, restore and rollback](#backups-restore-and-rollback)
- [Rules for developers](#rules-for-developers)
- [Limits of this setup](#limits-of-this-setup)
- [Setting it up again from scratch](#setting-it-up-again-from-scratch)

## The big picture

```text
 developer ──git push──▶ GitHub (eryon-ai/ringent, branch main)
                              │
                              ▼  .github/workflows/docker-image.yml
                     GitHub Actions builds the images
                              │
                              ▼
          ghcr.io/eryon-ai/ringent-api:main   (+ :<short-sha>)
          ghcr.io/eryon-ai/ringent-ui:main    (+ :<short-sha>)
                              │
                              ▼  every 5 min: deploy/local/auto_update.ps1
 ┌──────────────── laptop (Windows, Docker Desktop) ─────────────────┐
 │  D:\ringent   docker compose stack                             │
 │    api (FastAPI, :8000) ── runs DB migrations on start            │
 │    ui  (Next.js, :3010)                                           │
 │    postgres · redis · minio                                       │
 │    gateway (nginx) ◀── cloudflared ◀── https://app.ringent.in ◀── internet
 └───────────────────────────────────────────────────────────────────┘
```

**Public URL: <https://app.ringent.in>** (UI, API and recordings on one
address). It is fixed: it survives reboots and updates.

Nothing is built on the laptop. All building and testing happens in GitHub
Actions; the laptop only downloads finished images and runs them.

## What's on the laptop

| What | Where | Notes |
|---|---|---|
| Docker Desktop | installed per-user | WSL 2 backend |
| Docker's data disk (all images, volumes, DB data) | `D:\Docker\DockerDesktopWSL\disk\docker_data.vhdx` | moved off C: (C: is nearly full) |
| WSL / Docker resource limit | `C:\Users\<user>\.wslconfig` | **8 GB RAM, 2 CPUs, 2 GB swap** (swap file `D:\wsl\swap.vhdx`) |
| The running stack | `D:\ringent\` | see below |
| Repo checkout (for development only) | `C:\Users\<user>\Desktop\VoiceAgent\dograh` | the running app does **not** use this folder's code |

`.wslconfig` caps the whole Docker VM, so the app can never take more than
8 GB / 2 cores no matter what. (Without the cap, a dev container once grew
`vmmem` until Docker and WSL hung.) After editing it: `wsl --shutdown`, then
start Docker Desktop again.

### `D:\ringent\`

| File / folder | What it is |
|---|---|
| `docker-compose.yaml` | Copy of the repo's root `docker-compose.yaml`; the updater refreshes it from `main` |
| `docker-compose.override.yaml` | Laptop-only overrides: image tag, memory/CPU limit per service, ports (see below). Never overwritten |
| `.env` | Secrets and settings for this install. **Never commit or share it** |
| `auto_update.ps1` | Copy of `deploy/local/auto_update.ps1` that the scheduled task runs |
| `gateway\default.conf` | Copy of `deploy/local/gateway.conf`: nginx routing `/` → ui, `/api/v1/` → api, `/voice-audio/` → minio |
| `cloudflared\` | Named-tunnel files: `config.yml`, the tunnel credentials `<tunnel-id>.json` and `cert.pem`. **Secret, never share** |
| `logs\auto_update.log` | What the updater did, and any errors |
| `backups\pre-update-*.dump` | Database backup taken before each update (last 7 kept) |

Per-service limits in `docker-compose.override.yaml` (about 6.4 GB of the 8 GB):

| Service | RAM | CPU | Port on the laptop |
|---|---|---|---|
| api | 4 GB | 2 | `127.0.0.1:8000` |
| postgres | 1 GB | 1 | not published |
| ui | 512 MB | 1 | `127.0.0.1:3010` |
| minio | 512 MB | 0.5 | `127.0.0.1:9000`, console `127.0.0.1:9011` |
| redis | 256 MB | 0.5 | not published |
| gateway (nginx) | 64 MB | 0.5 | `127.0.0.1:8080` (same routing as the public URL, for testing on the laptop) |
| cloudflared | 128 MB | 0.5 | `127.0.0.1:2000` (metrics) |

Postgres and Redis aren't published so they don't clash with other projects
on 5432/6379. The MinIO console is on 9011 because Intel's graphics service
holds 9001 on this laptop.

Settings in `.env` that matter (values are secret; names only):

| Key | Value here | Why |
|---|---|---|
| `RINGENT_TAG` | `main` | which image tag to run (the updater follows it) |
| `PUBLIC_BASE_URL` / `PUBLIC_HOST` | `https://app.ringent.in` / `app.ringent.in` | the address used in webhooks, emailed links and recording URLs |
| `DEPLOYMENT_MODE` | `oss` | self-hosted mode, local email/password sign-in |
| `ENABLE_SIGNUP` | `true` | anyone with the URL can sign up… |
| `REQUIRE_ORGANIZATION_APPROVAL` | `true` | …but new companies wait for the super admin |
| `EMAIL_PROVIDER` | `log` | emails are written to the API log, not sent |
| `ENABLE_TELEMETRY` | `false` | |
| `OSS_JWT_SECRET`, `DATA_ENCRYPTION_KEY`, `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `MINIO_ROOT_*`, `TELEPHONY_WS_TOKEN_SECRET` | random | generated once by the setup scripts; changing `POSTGRES_PASSWORD` later does **not** change the existing database's password |

## CI/CD: from a push to a running app

1. A developer pushes (or merges a PR) to `main`.
2. **Build** — `.github/workflows/docker-image.yml` runs on every push to `main`
   (pushes that only touch `docs/`, `sdk/` or `*.md` are skipped). It builds
   `ringent-api` and `ringent-ui` and pushes them to GHCR as `:main` and
   `:<first 8 chars of the commit>`. Takes about 10–12 minutes.
3. **Deploy** — on the laptop, the scheduled task **"Ringent auto-update"**
   runs `D:\ringent\auto_update.ps1` every 5 minutes. It:
   1. exits quietly if Docker isn't running;
   2. fetches `origin/main` in the repo checkout and, if the root
      `docker-compose.yaml` changed, copies it in (after checking it's valid
      with the local `.env`; if not, it keeps the old one and logs an error);
   3. pulls `ringent-api:main` and `ringent-ui:main`;
   4. if nothing changed, stops there;
   5. otherwise backs up the database to `backups\`, runs
      `docker compose --profile tunnel up -d`, and waits up to 3 minutes for
      `GET /api/v1/health` to answer `ok`;
   6. writes the result to `logs\auto_update.log`.
4. **Migrations** — the API container runs `alembic upgrade head` every time it
   starts (`scripts/start_services_docker.sh`), so a new migration on `main`
   applies itself during step 3.5.

So from push to live is roughly **15–20 minutes**, with no one touching the
laptop. You don't need to `git pull` on the laptop for the app to update.

Only the containers whose image or config changed are recreated. The tunnel
container usually keeps running, so the public URL stays the same.

## GitHub Actions workflows

All in `.github/workflows/`. Everything except the image build is started by
hand (Actions tab → workflow → *Run workflow*, or `gh workflow run <file> --ref <branch>`).

| Workflow | When | What |
|---|---|---|
| `docker-image.yml` | **push to main**, releases, manual | builds and pushes the api/ui images |
| `api-tests.yml` | manual | backend `pytest` (stops at the first failure) |
| `ui-checks.yml` | manual | TypeScript, lint, vitest, `next build` |
| `e2e.yml` | manual | API + UI from source, Playwright, a live WebRTC call against mock providers |
| `regenerate.yml` | manual | regenerates the UI API client, SDKs and OpenAPI docs as a `regenerated` patch artifact |
| `load-test.yml` | manual | load test |
| `security-scan.yml` | scheduled / manual | dependency vulnerability scan |
| Dependabot | weekly | opens dependency-update PRs. **They are not merged automatically**; review them (major versions can break things) |

### After changing an API route

The UI uses a generated client (`ui/src/client/`). When you add or change a
backend route or schema:

```bash
gh workflow run regenerate.yml --ref <your-branch>
gh run download <run-id> -n regenerated -D /tmp/regen
git apply /tmp/regen/regenerated.patch
git commit -am "Regenerate clients" && git push
```

## Company approval and the super admin

Ringent has two levels of access:

- **Super admin** (`users.is_superuser`): the platform owner. Sees **Super
  Admin** in the user menu, with **Companies** (approve / reject / suspend /
  restore) and **Workflow Runs** across every company. Never blocked.
- **Team roles** inside each company: owner, admin, developer, supervisor,
  viewer (`api/services/auth/permissions.py`).

With `REQUIRE_ORGANIZATION_APPROVAL=true`:

| Company status | What its members can do |
|---|---|
| `pending` (new sign-up) | sign in and see "awaiting approval"; nothing else |
| `approved` | everything their role allows |
| `rejected` | sign in and see "not approved"; nothing else |
| `suspended` | every member blocked, no new calls, campaigns, API-key or embed use, until restored |

This is enforced in the API, not just the UI: `get_user`
(`api/services/auth/depends.py`) returns 403 for every request from a
non-approved company, and `authorize_workflow_run_start`
(`api/services/quota_service.py`) refuses every call start. The owner and
admins get an email on each status change, and it shows in their audit log.
Calls already in progress when a company is suspended are not cut off.

Making someone super admin (there's no button, on purpose):

```powershell
cd D:\ringent
docker compose exec postgres psql -U postgres -d postgres -c "update users set is_superuser = true where email = 'someone@example.com';"
```

They need to sign out and in again.

## Day-to-day commands

Run from `D:\ringent` (PowerShell):

| Task | Command |
|---|---|
| Status of every service | `docker compose --profile tunnel ps` |
| Start everything | `docker compose --profile tunnel up -d` |
| Stop everything (data is kept) | `docker compose --profile tunnel down` |
| API logs (live) | `docker compose logs -f api` |
| Emails (verification, invites) | `docker compose logs api \| Select-String "Subject"` |
| Tunnel status | `docker compose logs --tail 20 cloudflared` (look for `Registered tunnel connection`) |
| Health | `curl.exe -s http://localhost:8000/api/v1/health` |
| Memory / CPU per container | `docker stats --no-stream` |
| Update now instead of waiting | `powershell -ExecutionPolicy Bypass -File .\auto_update.ps1 -Repo C:\Users\<user>\Desktop\VoiceAgent\dograh` |
| What the updater did | `Get-Content .\logs\auto_update.log -Tail 30` |
| Pause auto-updates | `Disable-ScheduledTask -TaskName "Ringent auto-update"` |
| Resume auto-updates | `Enable-ScheduledTask -TaskName "Ringent auto-update"` |
| Database shell | `docker compose exec postgres psql -U postgres -d postgres` |

URLs: public <https://app.ringent.in>; on the laptop itself also
<http://localhost:3010> (UI), <http://localhost:8000> (API) and
<http://localhost:8080> (same routing as the public URL).

**Changing `.env`:** run `docker compose --profile tunnel up -d` afterwards.
`docker compose restart` does **not** apply `.env` changes.

## Backups, restore and rollback

A backup is taken automatically before every update. To take one by hand:

```powershell
docker compose exec -T postgres pg_dump -U postgres -d postgres -Fc -f /tmp/manual.dump
docker compose cp postgres:/tmp/manual.dump .\backups\manual.dump
```

**Roll back a bad update:**

1. `Disable-ScheduledTask -TaskName "Ringent auto-update"` (or it will
   upgrade again in 5 minutes).
2. Point at the last good build: in `.env` set `RINGENT_TAG=<short-sha>` of
   the good commit (every build is also tagged with its commit), then
   `docker compose --profile tunnel up -d`.
3. If the bad version ran a migration the old code can't handle, restore the
   backup taken just before it:

   ```powershell
   docker compose cp .\backups\pre-update-<time>.dump postgres:/tmp/restore.dump
   docker compose exec -T postgres pg_restore -U postgres -d postgres --clean --if-exists /tmp/restore.dump
   docker compose restart api
   ```

4. Fix forward on `main`, set `RINGENT_TAG=main` again, re-enable the task.

## Rules for developers

Because `main` deploys itself:

- **Only push working code to `main`.** Work on a branch; before merging run at
  least `api-tests.yml` and `ui-checks.yml` on the branch (and `e2e.yml` for
  bigger changes).
- **Migrations must work on existing data.** They run automatically against
  the real database. Add columns as nullable or with a `server_default`; never
  drop or rename something the previous version still reads in the same
  release.
- **New settings need a default.** A new `docker-compose.yaml` variable written
  as `${VAR:?...}` (required) will make the updater refuse the new compose file
  until someone adds it to `D:\ringent\.env`. Prefer `${VAR:-default}`, and
  tell the laptop owner when a new secret is needed.
- **New API route → regenerate the client** (see above) in the same branch.
- Never commit `.env` files or real keys.

## Limits of this setup

- The app is only up while the laptop is on, awake, online and Docker Desktop
  is running. Docker Desktop doesn't start with Windows unless *Settings →
  General → Start Docker Desktop when you sign in* is ticked; the containers
  themselves come back by themselves once Docker is running.
- Browser (WebRTC) calls from outside the laptop's network usually fail: the
  tunnel carries HTTP/WebSocket only, not the UDP media coturn needs. Phone
  calls through a telephony provider work.
- 2 CPUs handle a handful of simultaneous calls (speech, LLM and TTS run on
  provider APIs). Measure with `load-test.yml` before promising more.
- This is a test/demo server, not production. For real customers use a VPS
  (`deploy/hostinger/`).

## Setting it up again from scratch

On a Windows machine with Docker Desktop (WSL 2):

1. Create `C:\Users\<user>\.wslconfig`:

   ```ini
   [wsl2]
   memory=8GB
   processors=2
   swap=2GB
   swapFile=D:\\wsl\\swap.vhdx
   ```

   then `wsl --shutdown` and start Docker Desktop.
2. Docker Desktop → Settings → Resources → Advanced → *Disk image location* →
   `D:\Docker`. (If it says "Failed to apply settings": Docker misreads
   robocopy's exit code 1, which means success. Quit Docker, copy
   `%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx` to
   `D:\Docker\DockerDesktopWSL\disk\`, set `"CustomWslDistroDir":
   "D:\\Docker\\DockerDesktopWSL"` in `%APPDATA%\Docker\settings-store.json`, and
   start Docker.)
3. `docker login ghcr.io` with a GitHub token that can read the org's packages.
4. Create `D:\ringent`, copy in the repo's `docker-compose.yaml` and
   `deploy/local/auto_update.ps1`, write the `docker-compose.override.yaml`
   described above, and create `.env` with the keys from the table above
   (generate each secret with 32 random bytes as hex).
5. Public URL. The domain `ringent.in` (bought on Hostinger) uses
   Cloudflare's nameservers. The tunnel is made with the cloudflared CLI, so no
   Zero Trust signup or card is needed:

   ```powershell
   $cf = 'docker run --rm -v D:\ringent\cloudflared:/home/nonroot/.cloudflared cloudflare/cloudflared:latest'
   iex "$cf tunnel login"                     # open the link, pick ringent.in, Authorize
   iex "$cf tunnel create ringent-laptop"  # writes <tunnel-id>.json
   iex "$cf tunnel route dns ringent-laptop app.ringent.in"
   ```

   Then write `cloudflared\config.yml` (the tunnel id, `credentials-file:
   /etc/cloudflared/<tunnel-id>.json`, and ingress `app.ringent.in` →
   `http://gateway:80` followed by `http_status:404`), copy
   `deploy/local/gateway.conf` to `gateway\default.conf`, add the `gateway`
   service and the `cloudflared` `command` / `volumes` to the override (copy
   them from the running `docker-compose.override.yaml`), and set
   `PUBLIC_BASE_URL` and `PUBLIC_HOST` in `.env`.
6. `docker compose --profile tunnel up -d`, open <https://app.ringent.in>,
   sign up, and make yourself super admin (see above). Approve your own
   company under Super Admin → Companies.
7. Install the updater:

   ```powershell
   cd D:\ringent
   powershell -ExecutionPolicy Bypass -File .\auto_update.ps1 -Install -Repo C:\Users\<user>\Desktop\VoiceAgent\dograh
   ```
