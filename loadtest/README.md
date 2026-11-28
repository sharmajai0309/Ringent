# Load test

Measures what one Ringent API worker costs per concurrent call — RAM, CPU and
event-loop lag — and how many calls it handles before quality drops. Use the
result to size servers and to set the Helm `K` (calls per pod).

## What it runs

- **Stack** (`docker-compose.yaml`): the published API image with Postgres, Redis
  and MinIO, one uvicorn worker, billing off.
- **Mock AI** (`mock_ai.py`): an OpenAI-compatible server for the LLM,
  transcription and speech. The test organization's models point at it, so calls
  run the real pipeline — WebRTC, VAD, turn detection, STT, LLM, TTS — with
  provider-like delays but no provider bills or rate limits.
- **Callers** (`loadgen.py`): each one does what the website widget does —
  `POST /public/embed/init`, the public signaling WebSocket, a WebRTC call with
  aiortc — and speaks a recorded Hinglish utterance every few seconds.
- **Stages** (`run.py`): for each concurrency level, callers start over a ramp
  window, hold their calls, and hang up. `docker stats` and
  `/health/active-calls` are sampled throughout.
- **Report** (`report.py`): a Markdown table per stage, RAM per call, and the
  highest stage that passed.

A stage passes when at least 99% of calls get bot audio, the worker's event-loop
lag p95 stays under 100 ms, and the first bot audio arrives within 3 s (p95).

## Run it (GitHub Actions)

Actions → **Load test** → **Run workflow**, or:

```bash
gh workflow run load-test.yml -R eryon-ai/ringent \
  -f stages=1,5,10,20,30 -f call_seconds=60
```

The run summary shows the report; `results.json`, `report.md` and the API log
are attached as the `load-test-results` artifact. Nothing runs on your laptop.

Inputs:

| Input | Default | Meaning |
|---|---|---|
| `api_image` | empty | Image under test; empty picks `:latest`, else the newest commit with a published image |
| `stages` | `1,5,10,20` | Concurrent calls per stage |
| `call_seconds` | `60` | Length of each call |

## Run it on a server

On any Linux machine with Docker and Python 3.12:

```bash
cd loadtest
docker compose up -d
pip install -r requirements.txt
espeak-ng -v hi -w speech.wav "namaste, kal raat aath baje chaar logon ke liye table chahiye"
python seed.py
python run.py --stages 1,5,10,20,40 --container ringent-loadtest-api-1
python report.py results.json
docker compose down -v
```

Any 16-bit WAV of someone speaking works as `speech.wav`. Run it on a machine
the size of your production servers for numbers you can size from directly.

## Reading the numbers

- **RAM per call** × calls per worker × workers, plus the idle footprint, sizes
  a server.
- **Loop lag** is the saturation signal: once a worker's event loop lags, audio
  stutters and replies slow down. Keep `K` below the highest passing stage.
- The callers run on the same machine as the server, so CPU numbers overstate
  the server's share — especially on GitHub's small runners.
- Real providers add their own network and buffering cost. Before going live,
  repeat a small stage with the organization on real keys.
