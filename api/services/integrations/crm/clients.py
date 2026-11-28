"""Minimal CRM clients: find-or-create the customer by phone, then add a note."""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime

import httpx

from api.services.workflow.call_outcome import CallOutcome
from api.utils.url_security import avalidate_outbound_url, guarded_transport

TIMEOUT = httpx.Timeout(20.0)
HUBSPOT_URL = os.getenv("HUBSPOT_API_URL", "https://api.hubapi.com")
# HubSpot's default association type id for note -> contact.
HUBSPOT_NOTE_TO_CONTACT = 202


class CrmError(Exception):
    # The CRM said no, or nothing was sent. A 5xx sets this False: it may have been written.
    definite_failure = True


def _split_name(name: str | None) -> tuple[str, str]:
    parts = (name or "").split()
    if not parts:
        return "", ""
    return parts[0], " ".join(parts[1:])


def _check(response: httpx.Response, what: str) -> dict:
    if response.status_code >= 300:
        error = CrmError(
            f"{what} failed ({response.status_code}): {response.text[:300]}"
        )
        error.definite_failure = response.status_code < 500
        raise error
    try:
        return response.json()
    except ValueError:
        return {}


# ---------------------------------------------------------------------------
# HubSpot
# ---------------------------------------------------------------------------


async def sync_hubspot(outcome: CallOutcome, *, token: str) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(
        base_url=HUBSPOT_URL, headers=headers, timeout=TIMEOUT
    ) as client:
        search = _check(
            await client.post(
                "/crm/v3/objects/contacts/search",
                json={
                    "filterGroups": [
                        {
                            "filters": [
                                {
                                    "propertyName": "phone",
                                    "operator": "EQ",
                                    "value": outcome.phone_number,
                                }
                            ]
                        }
                    ],
                    "limit": 1,
                },
            ),
            "HubSpot contact search",
        )
        results = search.get("results") or []
        created = False
        if results:
            contact_id = results[0]["id"]
        else:
            first, last = _split_name(outcome.customer_name)
            properties = {"phone": outcome.phone_number}
            if first:
                properties["firstname"] = first
            if last:
                properties["lastname"] = last
            if outcome.customer_email:
                properties["email"] = outcome.customer_email
            contact = _check(
                await client.post(
                    "/crm/v3/objects/contacts", json={"properties": properties}
                ),
                "HubSpot contact create",
            )
            contact_id = contact["id"]
            created = True

        note = _check(
            await client.post(
                "/crm/v3/objects/notes",
                json={
                    "properties": {
                        "hs_timestamp": datetime.now(UTC).isoformat(),
                        "hs_note_body": outcome.note_text().replace("\n", "<br>"),
                    },
                    "associations": [
                        {
                            "to": {"id": contact_id},
                            "types": [
                                {
                                    "associationCategory": "HUBSPOT_DEFINED",
                                    "associationTypeId": HUBSPOT_NOTE_TO_CONTACT,
                                }
                            ],
                        }
                    ],
                },
            ),
            "HubSpot note create",
        )
    return {
        "contact_id": contact_id,
        "contact_created": created,
        "note_id": note.get("id"),
    }


# ---------------------------------------------------------------------------
# LeadSquared
# ---------------------------------------------------------------------------


def _leadsquared_base(host: str) -> str:
    host = re.sub(r"^https?://", "", host.strip()).strip("/")
    return f"https://{host}/v2"


async def sync_leadsquared(
    outcome: CallOutcome, *, access_key: str, secret_key: str, host: str
) -> dict:
    params = {"accessKey": access_key, "secretKey": secret_key}
    first, last = _split_name(outcome.customer_name)
    attributes = [
        {"Attribute": "Phone", "Value": outcome.phone_number},
        {"Attribute": "SearchBy", "Value": "Phone"},
    ]
    if first:
        attributes.append({"Attribute": "FirstName", "Value": first})
    if last:
        attributes.append({"Attribute": "LastName", "Value": last})
    if outcome.customer_email:
        attributes.append(
            {"Attribute": "EmailAddress", "Value": outcome.customer_email}
        )

    base_url = _leadsquared_base(host)
    try:
        await avalidate_outbound_url(base_url, field_name="LeadSquared host")
    except ValueError as e:
        raise CrmError(str(e)) from e

    async with httpx.AsyncClient(
        base_url=base_url, params=params, timeout=TIMEOUT, transport=guarded_transport()
    ) as client:
        lead = _check(
            await client.post(
                "/LeadManagement.svc/Lead.CreateOrUpdate", json=attributes
            ),
            "LeadSquared lead upsert",
        )
        lead_id = (lead.get("Message") or {}).get("Id")
        if not lead_id:
            raise CrmError(f"LeadSquared returned no lead id: {str(lead)[:300]}")
        _check(
            await client.post(
                "/LeadManagement.svc/CreateNote",
                json={"RelatedProspectId": lead_id, "Note": outcome.note_text()},
            ),
            "LeadSquared note create",
        )
    return {"lead_id": lead_id}


# ---------------------------------------------------------------------------
# Zoho CRM
# ---------------------------------------------------------------------------


def _zoho_domain(region: str | None) -> str:
    region = (region or "in").strip().lstrip(".").lower() or "in"
    if not re.fullmatch(r"[a-z]{2,3}(\.[a-z]{2,3})?", region):
        raise CrmError(f"Unknown Zoho data center '{region}'")
    return region


async def sync_zoho(
    outcome: CallOutcome,
    *,
    refresh_token: str,
    client_id: str,
    client_secret: str,
    region: str | None,
) -> dict:
    domain = _zoho_domain(region)
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        token = _check(
            await client.post(
                f"https://accounts.zoho.{domain}/oauth/v2/token",
                params={
                    "refresh_token": refresh_token,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "grant_type": "refresh_token",
                },
            ),
            "Zoho token refresh",
        )
        access_token = token.get("access_token")
        if not access_token:
            raise CrmError(
                f"Zoho token refresh failed: {token.get('error', 'no token')}"
            )
        headers = {"Authorization": f"Zoho-oauthtoken {access_token}"}
        api = f"https://www.zohoapis.{domain}/crm/v2"

        first, last = _split_name(outcome.customer_name)
        record = {
            "Last_Name": last or first or outcome.phone_number,
            "Phone": outcome.phone_number,
            "Lead_Source": "Ringent",
        }
        if first and last:
            record["First_Name"] = first
        if outcome.customer_email:
            record["Email"] = outcome.customer_email

        upsert = _check(
            await client.post(
                f"{api}/Leads/upsert",
                headers=headers,
                json={"data": [record], "duplicate_check_fields": ["Phone"]},
            ),
            "Zoho lead upsert",
        )
        row = (upsert.get("data") or [{}])[0]
        if row.get("status") != "success":
            raise CrmError(f"Zoho lead upsert failed: {str(row)[:300]}")
        lead_id = row["details"]["id"]
        _check(
            await client.post(
                f"{api}/Leads/{lead_id}/Notes",
                headers=headers,
                json={
                    "data": [
                        {
                            "Note_Title": f"Ringent call: {outcome.disposition or 'completed'}",
                            "Note_Content": outcome.note_text(),
                        }
                    ]
                },
            ),
            "Zoho note create",
        )
    return {"lead_id": lead_id, "action": row.get("action")}
