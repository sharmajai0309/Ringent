"""WhatsApp Cloud API: send an approved template message."""

from __future__ import annotations

import os
import re

import httpx

GRAPH_URL = os.getenv("WHATSAPP_GRAPH_URL", "https://graph.facebook.com/v21.0")
# WhatsApp rejects template parameters that are empty, contain newlines or
# tabs, or have more than four consecutive spaces.
_MAX_PARAMETER_LENGTH = 1000


class WhatsAppError(Exception):
    # Meta said no. A 5xx sets this False: the message may have gone.
    definite_failure = True


def clean_parameter(value: str) -> str:
    text = re.sub(r"[\r\n\t]+", " ", str(value))
    text = re.sub(r" {4,}", "   ", text).strip()
    return (text or "-")[:_MAX_PARAMETER_LENGTH]


async def send_template(
    *,
    phone_number_id: str,
    access_token: str,
    to: str,
    template_name: str,
    language: str,
    body_parameters: list[str],
) -> dict:
    payload: dict = {
        "messaging_product": "whatsapp",
        "to": to.lstrip("+"),
        "type": "template",
        "template": {"name": template_name, "language": {"code": language}},
    }
    if body_parameters:
        payload["template"]["components"] = [
            {
                "type": "body",
                "parameters": [
                    {"type": "text", "text": clean_parameter(value)}
                    for value in body_parameters
                ],
            }
        ]
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            f"{GRAPH_URL}/{phone_number_id.strip()}/messages",
            headers={"Authorization": f"Bearer {access_token.strip()}"},
            json=payload,
        )
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code >= 300:
        error = body.get("error") or {}
        failure = WhatsAppError(
            f"WhatsApp API {response.status_code}: "
            f"{error.get('message') or response.text[:300]}"
        )
        failure.definite_failure = response.status_code < 500
        raise failure
    messages = body.get("messages") or [{}]
    return {"message_id": messages[0].get("id")}
