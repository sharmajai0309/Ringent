"""Stand-ins for every external service the end-to-end test touches.

- OpenAI-compatible LLM / transcription / speech (as in loadtest/mock_ai.py),
  with one addition: when the request offers a calendar tool, the LLM first
  checks availability, then books the first free slot, then replies.
- Cal.com (/cal/v2), HubSpot (/hubspot) and the WhatsApp Cloud API
  (/whatsapp) — each records what it received.
- GET /_records returns everything recorded, for the test to assert on.

Run: uvicorn mock_services:app --host 127.0.0.1 --port 9100
"""

import asyncio
import json
import sys
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "loadtest"))
import mock_ai  # noqa: E402

app = FastAPI()
RECORDS: dict[str, list] = {"llm_tool_calls": [], "cal_slots": [], "cal_bookings": [], "hubspot": [], "whatsapp": []}

app.get("/v1/models")(mock_ai.models)
app.post("/v1/audio/transcriptions")(mock_ai.transcriptions)
app.post("/v1/audio/speech")(mock_ai.speech)


@app.get("/_records")
async def records():
    return RECORDS


def _called_functions(messages: list[dict]) -> list[str]:
    names = []
    for message in messages:
        for call in message.get("tool_calls") or []:
            names.append((call.get("function") or {}).get("name", ""))
    return names


def _last_tool_result(messages: list[dict]) -> dict:
    for message in reversed(messages):
        if message.get("role") == "tool":
            try:
                return json.loads(message.get("content") or "{}")
            except (TypeError, ValueError):
                return {}
    return {}


def _next_tool_call(body: dict) -> tuple[str, dict] | None:
    """The calendar function the scripted caller wants next, if any."""
    tools = [((t.get("function") or {}).get("name") or "") for t in body.get("tools") or []]
    availability = next((t for t in tools if t.endswith("_check_availability")), None)
    book = next((t for t in tools if t.endswith("_book")), None)
    if not availability or not book:
        return None
    called = _called_functions(body.get("messages") or [])
    if availability not in called:
        return availability, {"days": 2}
    if book not in called:
        slots = _last_tool_result(body.get("messages") or []).get("available_slots") or []
        if slots:
            return book, {
                "start_time": slots[0],
                "name": "Asha Verma",
                "email": "asha@example.com",
                "notes": "E2E booking",
            }
    return None


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    body = await request.json()
    tool_call = _next_tool_call(body) if body.get("stream") else None
    if tool_call is None:
        return await mock_ai.chat_completions(_Replay(body))

    name, arguments = tool_call
    RECORDS["llm_tool_calls"].append({"name": name, "arguments": arguments})
    model = body.get("model", "mock-llm")

    async def stream():
        cid, created = "chatcmpl-tool", int(time.time())
        yield mock_ai._chunk(cid, created, model, {"role": "assistant", "content": None}, None)
        yield mock_ai._chunk(
            cid,
            created,
            model,
            {
                "tool_calls": [
                    {
                        "index": 0,
                        "id": f"call_{len(RECORDS['llm_tool_calls'])}",
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(arguments)},
                    }
                ]
            },
            None,
        )
        yield mock_ai._chunk(cid, created, model, {}, "tool_calls")
        yield "data: [DONE]\n\n"

    await asyncio.sleep(mock_ai.LLM_TTFT_S)
    return StreamingResponse(stream(), media_type="text/event-stream")


class _Replay:
    """Hands an already-read JSON body to mock_ai's handler."""

    def __init__(self, body: dict):
        self._body = body

    async def json(self):
        return self._body


# ---------------------------------------------------------------------------
# Cal.com
# ---------------------------------------------------------------------------


@app.get("/cal/v2/slots")
async def cal_slots(request: Request):
    params = dict(request.query_params)
    RECORDS["cal_slots"].append({"params": params, "auth": request.headers.get("authorization")})
    day = params.get("start", "2099-01-01")
    return {
        "status": "success",
        "data": {day: [{"start": f"{day}T11:00:00.000+05:30"}, {"start": f"{day}T11:30:00.000+05:30"}]},
    }


@app.post("/cal/v2/bookings")
async def cal_book(request: Request):
    body = await request.json()
    RECORDS["cal_bookings"].append({"body": body, "auth": request.headers.get("authorization")})
    return JSONResponse(
        {"status": "success", "data": {"uid": f"bk_{len(RECORDS['cal_bookings'])}", "start": body.get("start")}},
        status_code=201,
    )


# ---------------------------------------------------------------------------
# HubSpot
# ---------------------------------------------------------------------------


@app.post("/hubspot/crm/v3/objects/contacts/search")
async def hubspot_search(request: Request):
    RECORDS["hubspot"].append({"op": "search", "body": await request.json()})
    return {"results": []}


@app.post("/hubspot/crm/v3/objects/contacts")
async def hubspot_contact(request: Request):
    RECORDS["hubspot"].append({"op": "create_contact", "body": await request.json()})
    return JSONResponse({"id": "hs_contact_1"}, status_code=201)


@app.post("/hubspot/crm/v3/objects/notes")
async def hubspot_note(request: Request):
    RECORDS["hubspot"].append({"op": "create_note", "body": await request.json()})
    return JSONResponse({"id": "hs_note_1"}, status_code=201)


# ---------------------------------------------------------------------------
# WhatsApp Cloud API
# ---------------------------------------------------------------------------


@app.post("/whatsapp/{phone_number_id}/messages")
async def whatsapp_send(phone_number_id: str, request: Request):
    RECORDS["whatsapp"].append(
        {
            "phone_number_id": phone_number_id,
            "auth": request.headers.get("authorization"),
            "body": await request.json(),
        }
    )
    return {"messaging_product": "whatsapp", "messages": [{"id": "wamid.e2e"}]}


@app.get("/health")
async def health():
    return Response("ok")
