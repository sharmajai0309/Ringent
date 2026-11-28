> **Local run, 2026-10-25, not a capacity figure.** API from source (one uvicorn worker) on a
> macOS arm64 laptop with 8 CPUs, Python 3.13, an isolated database and Redis db 5, AI providers
> replaced by `mock_ai.py`, callers (aiortc) on the same machine, no TLS, no carrier, no billing.
> Command: `python run.py --stages 1,5,10,20 --call-seconds 30 --turn-period 8 --ramp-seconds 5
> --cooldown 10 --pid <api pid>`. One run per stage (n = calls in the stage; p95 of 10 or 20 calls is
> the worst one or two). Memory is process RSS, which macOS reports without compressed pages, so
> it is a lower bound and not monotonic here: ignore the "RAM per call" slope below. The CPU column
> is the API process only and can exceed 100% (threads). A first run of the same stages gave first
> bot audio p95 of 1.1 / 1.2 / 6.4 / 2.1 s. Median first audio stayed at ~1.1 s; a few calls at
> 10 and 20 concurrent took 2.8-7 s, cause not established (the generator shares the CPU).
> After the run: 0 active calls, no concurrency keys left in Redis, 0 ERROR lines in the API log.

# Ringent load test

Calls of 30s through the website-widget WebRTC path, one utterance every 8s, against one API worker. AI providers are mocked, so the numbers are Ringent's own cost per call.

Idle API container memory: **50 MiB**

| Concurrent calls | Success | Connect p95 | First bot audio p50 / p95 | RAM (plateau) | RAM per call | CPU (plateau) | Loop lag p95 | Pass |
|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| 1 | 100% | 0.31 s | 1.13 / 1.13 s | 120 MiB | 70 MiB | 20% | 16 ms | ✅ |
| 5 | 100% | 0.27 s | 1.13 / 1.16 s | 146 MiB | 19 MiB | 48% | 2 ms | ✅ |
| 10 | 100% | 0.25 s | 1.10 / 6.46 s | 235 MiB | 19 MiB | 85% | 2 ms | ❌ |
| 20 | 100% | 1.06 s | 1.15 / 6.79 s | 170 MiB | 6 MiB | 171% | 17 ms | ❌ |

## Summary

- **RAM per concurrent call:** about **3 MiB** (slope across stages).
- **Calls one API worker handled cleanly:** **5** (highest stage with ≥99% success, loop lag p95 < 100 ms, first bot audio p95 < 3 s).

## Reading this

- **RAM per call** sizes servers: workers × calls per worker × RAM per call, plus the idle footprint.
- **Loop lag** is the saturation signal: once a worker's event loop lags, audio stutters and turns slow down. Set the Helm `K` (calls per pod) below the limit.
- The load generator shares the machine with the server, so CPU numbers are an upper bound for the server's share.
- Real providers add their own network and buffering cost; repeat a small stage with real keys before going live.

