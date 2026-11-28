"""Real-estate CRM: buyers and sellers, properties (with document records), listings,
enquiries, site visits, offers, brokers and the dashboard.

Everything runs inside the business named by ``X-Business-Id`` and needs the Real Estate
template installed there. Buyers and sellers are the shared CRM contacts with a profile;
brokers are the business's CRM staff; a site visit is a CRM appointment, so a broker can't
be double booked or sent to a visit during leave.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from api.db import db_client
from api.db.crm_models import CrmAppointmentModel, CrmStaffModel
from api.db.estate_models import (
    EstateEnquiryModel,
    EstateListingModel,
    EstateOfferModel,
    EstatePropertyModel,
    EstateSiteVisitModel,
)
from api.db.gym_client import GymConflict, GymNotFound
from api.routes.crm import _by, _http
from api.services.auth.permissions import Permission as P
from api.services.crm import availability, operations, templates
from api.services.crm.access import CrmActor, crm_actor
from api.services.crm.operations import CrmError

router = APIRouter(prefix="/crm/estate", tags=["real estate"])

VIEW = (P.CRM_CONTACTS_VIEW, P.CRM_LEADS_VIEW)
PropertyType = Literal["apartment", "villa", "house", "plot", "commercial", "other"]
PropertyStatus = Literal[
    "draft", "available", "under_offer", "sold", "rented", "withdrawn"
]
EnquiryStatus = Literal[
    "new", "contacted", "visit_scheduled", "negotiating", "won", "lost"
]


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _amt(value) -> str | None:
    return None if value is None else f"{Decimal(str(value)):.2f}"


async def _require_estate(actor: CrmActor) -> None:
    if "estate_properties" not in await templates.installed_modules(
        actor.organization_id
    ):
        raise HTTPException(
            status_code=404, detail="Install the Real Estate template to use this."
        )


def _guard(error: Exception) -> HTTPException:
    if isinstance(error, GymNotFound):
        return HTTPException(status_code=404, detail=str(error))
    return HTTPException(status_code=409, detail=str(error))


async def _need_broker(actor: CrmActor, broker_id: int | None) -> None:
    if (
        broker_id is not None
        and await db_client.crm_get(CrmStaffModel, actor.organization_id, broker_id)
        is None
    ):
        raise HTTPException(status_code=404, detail="Broker not found.")


async def _need_contact(actor: CrmActor, contact_id: int):
    contact = await db_client.get_crm_contact(
        actor.organization_id, contact_id, actor.scope
    )
    if contact is None:
        raise HTTPException(status_code=404, detail="Contact not found.")
    return contact


async def _need_property(
    actor: CrmActor, property_id: int | None
) -> EstatePropertyModel | None:
    if property_id is None:
        return None
    prop = await db_client.crm_get(
        EstatePropertyModel, actor.organization_id, property_id
    )
    if prop is None:
        raise HTTPException(status_code=404, detail="Property not found.")
    return prop


# ------------------------------------------------------------------------ buyers and sellers


class PartyIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    phone: str = Field(min_length=5, max_length=40)
    email: str | None = Field(default=None, max_length=320)
    roles: list[Literal["buyer", "seller"]] = Field(min_length=1, max_length=2)
    looking_to: Literal["buy", "rent"] | None = None
    budget_min: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
    budget_max: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
    preferred_locations: str | None = Field(default=None, max_length=300)
    property_types: list[PropertyType] = Field(default_factory=list, max_length=6)
    notes: str | None = Field(default=None, max_length=2000)


class PartyPatch(BaseModel):
    roles: list[Literal["buyer", "seller"]] | None = Field(
        default=None, min_length=1, max_length=2
    )
    looking_to: Literal["buy", "rent"] | None = None
    budget_min: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
    budget_max: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
    preferred_locations: str | None = Field(default=None, max_length=300)
    property_types: list[PropertyType] | None = Field(default=None, max_length=6)
    notes: str | None = Field(default=None, max_length=2000)


def _party_out(party, name=None, phone=None, email=None) -> dict:
    return {
        "contact_id": party.contact_id,
        "name": name,
        "phone": phone,
        "email": email,
        "roles": party.roles,
        "looking_to": party.looking_to,
        "budget_min": _amt(party.budget_min),
        "budget_max": _amt(party.budget_max),
        "preferred_locations": party.preferred_locations,
        "property_types": party.property_types,
        "notes": party.notes,
    }


@router.get("/parties")
async def list_parties(
    role: Literal["buyer", "seller"],
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    actor: CrmActor = Depends(crm_actor(*VIEW)),
):
    await _require_estate(actor)
    rows, total = await db_client.estate_list_parties(
        actor.organization_id,
        actor.scope,
        role=role,
        q=q,
        limit=page_size,
        offset=(page - 1) * page_size,
    )
    return {
        "items": [
            _party_out(r["party"], r["name"], r["phone"], r["email"]) for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/parties", status_code=201)
async def create_party(
    body: PartyIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE, P.CRM_LEADS_MANAGE)),
):
    await _require_estate(actor)
    try:
        contact = await operations.create_contact(
            actor.organization_id,
            _by(actor),
            name=body.name,
            phone=body.phone,
            email=body.email,
            lifecycle="lead",
            assigned_user_id=actor.user_id if actor.scope.assigned_only else None,
        )
    except CrmError as e:
        raise _http(e)
    try:
        party = await db_client.estate_upsert_party(
            actor.organization_id,
            contact.id,
            roles=sorted(set(body.roles)),
            **body.model_dump(exclude={"name", "phone", "email", "roles"}),
        )
    except GymConflict as e:
        raise _guard(e)
    return _party_out(party, contact.name, contact.phone, contact.email)


@router.get("/parties/{contact_id}")
async def get_party(contact_id: int, actor: CrmActor = Depends(crm_actor(*VIEW))):
    await _require_estate(actor)
    contact = await _need_contact(actor, contact_id)
    party = await db_client.estate_get_party(actor.organization_id, contact_id)
    if party is None:
        raise HTTPException(
            status_code=404, detail="This contact has no buyer or seller profile."
        )
    enquiries, _ = await db_client.estate_list_enquiries(
        actor.organization_id, actor.scope, contact_id=contact_id, limit=50
    )
    return {
        **_party_out(party, contact.name, contact.phone, contact.email),
        "enquiries": [
            {
                "id": e["enquiry"].id,
                "status": e["enquiry"].status,
                "property": e["property"],
            }
            for e in enquiries
        ],
    }


@router.put("/parties/{contact_id}")
async def put_party(
    contact_id: int,
    body: PartyPatch,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE, P.CRM_LEADS_MANAGE)),
):
    """Add or change the buyer/seller profile of a contact that already exists."""
    await _require_estate(actor)
    contact = await _need_contact(actor, contact_id)
    changes = body.model_dump(exclude_unset=True)
    if "roles" in changes:
        changes["roles"] = sorted(set(changes["roles"]))
    existing = await db_client.estate_get_party(actor.organization_id, contact_id)
    if existing is None and "roles" not in changes:
        raise HTTPException(
            status_code=400,
            detail="Say whether this contact is a buyer, a seller or both.",
        )
    try:
        party = await db_client.estate_upsert_party(
            actor.organization_id, contact_id, **changes
        )
    except GymConflict as e:
        raise _guard(e)
    return _party_out(party, contact.name, contact.phone, contact.email)


# ------------------------------------------------------------------------ properties


class PropertyIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    property_type: PropertyType = "apartment"
    purpose: Literal["sale", "rent"] = "sale"
    locality: str | None = Field(default=None, max_length=160)
    city: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=400)
    price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    area_sqft: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=2
    )
    bedrooms: int | None = Field(default=None, ge=0, le=50)
    bathrooms: int | None = Field(default=None, ge=0, le=50)
    status: PropertyStatus = "draft"
    seller_contact_id: int | None = None
    assigned_broker_id: int | None = None
    description: str | None = Field(default=None, max_length=4000)
    attributes: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class PropertyPatch(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    property_type: PropertyType | None = None
    purpose: Literal["sale", "rent"] | None = None
    locality: str | None = Field(default=None, max_length=160)
    city: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=400)
    price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    area_sqft: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=2
    )
    bedrooms: int | None = Field(default=None, ge=0, le=50)
    bathrooms: int | None = Field(default=None, ge=0, le=50)
    status: PropertyStatus | None = None
    seller_contact_id: int | None = None
    assigned_broker_id: int | None = None
    description: str | None = Field(default=None, max_length=4000)
    attributes: dict[str, str | int | float | bool | None] | None = None


# What a property of each type can carry besides the common fields; others are refused.
ATTRIBUTES = {
    "apartment": {
        "floor",
        "total_floors",
        "facing",
        "furnishing",
        "parking",
        "lift",
        "society",
    },
    "villa": {"plot_sqft", "floors", "facing", "furnishing", "parking", "garden"},
    "house": {"plot_sqft", "floors", "facing", "furnishing", "parking"},
    "plot": {
        "plot_sqft",
        "dimensions",
        "facing",
        "road_width_ft",
        "corner_plot",
        "approval",
    },
    "commercial": {"floor", "frontage_ft", "furnishing", "parking", "usage"},
    "other": set(),
}
FORWARD = {
    "draft": {"available", "withdrawn"},
    "available": {"under_offer", "sold", "rented", "withdrawn", "draft"},
    "under_offer": {"available", "sold", "rented", "withdrawn"},
    "sold": set(),
    "rented": {"available"},
    "withdrawn": {"available", "draft"},
}


def _check_attributes(property_type: str, attributes: dict | None) -> None:
    unknown = set(attributes or {}) - ATTRIBUTES[property_type]
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"A {property_type} has no {', '.join(sorted(unknown))}. Allowed: {', '.join(sorted(ATTRIBUTES[property_type])) or 'none'}.",
        )


def _check_listable(values: dict) -> None:
    if values.get("status") == "available" and (
        values.get("price") is None or not values.get("title")
    ):
        raise HTTPException(
            status_code=400,
            detail="A property needs a price before it can be listed as available.",
        )


def _property_out(p: EstatePropertyModel, broker=None, seller=None) -> dict:
    return {
        "id": p.id,
        "title": p.title,
        "property_type": p.property_type,
        "purpose": p.purpose,
        "locality": p.locality,
        "city": p.city,
        "address": p.address,
        "price": _amt(p.price),
        "area_sqft": _amt(p.area_sqft),
        "bedrooms": p.bedrooms,
        "bathrooms": p.bathrooms,
        "status": p.status,
        "seller_contact_id": p.seller_contact_id,
        "seller": seller,
        "assigned_broker_id": p.assigned_broker_id,
        "broker": broker,
        "description": p.description,
        "attributes": p.attributes,
        "documents": p.documents,
        "created_at": p.created_at,
    }


@router.get("/properties")
async def list_properties(
    q: str | None = Query(default=None, max_length=100),
    status: PropertyStatus | None = None,
    property_type: PropertyType | None = None,
    purpose: Literal["sale", "rent"] | None = None,
    city: str | None = Query(default=None, max_length=100),
    locality: str | None = Query(default=None, max_length=100),
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    bedrooms: int | None = Query(default=None, ge=0, le=50),
    broker_id: int | None = None,
    seller_id: int | None = None,
    sort: Literal["newest", "price_asc", "price_desc", "title"] = "newest",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    actor: CrmActor = Depends(crm_actor(*VIEW)),
):
    await _require_estate(actor)
    rows, total = await db_client.estate_list_properties(
        actor.organization_id,
        q=q,
        status=status,
        property_type=property_type,
        purpose=purpose,
        city=city,
        locality=locality,
        min_price=min_price,
        max_price=max_price,
        bedrooms=bedrooms,
        broker_id=broker_id,
        seller_id=seller_id,
        sort=sort,
        limit=page_size,
        offset=(page - 1) * page_size,
    )
    return {
        "items": [_property_out(r["property"], r["broker"], r["seller"]) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/properties", status_code=201)
async def create_property(
    body: PropertyIn, actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE))
):
    await _require_estate(actor)
    values = body.model_dump()
    _check_attributes(body.property_type, body.attributes)
    _check_listable(values)
    await _need_broker(actor, body.assigned_broker_id)
    if body.seller_contact_id is not None:
        await _need_contact(actor, body.seller_contact_id)
    try:
        prop = await db_client.crm_create(
            EstatePropertyModel,
            actor.organization_id,
            created_by_user_id=actor.user_id,
            **values,
        )
    except (
        Exception
    ) as e:  # a foreign key refusing a broker or seller of another business
        raise HTTPException(
            status_code=409,
            detail="The seller or broker does not belong to this business.",
        ) from e
    return _property_out(prop)


@router.get("/properties/{property_id}")
async def property_detail(
    property_id: int, actor: CrmActor = Depends(crm_actor(*VIEW))
):
    await _require_estate(actor)
    d = await db_client.estate_property_detail(actor.organization_id, property_id)
    if d is None:
        raise HTTPException(status_code=404, detail="Property not found.")
    return {
        **_property_out(
            d["property"],
            d["broker"].name if d["broker"] else None,
            d["seller"].name if d["seller"] else None,
        ),
        "listings": [
            {
                "id": li.id,
                "channel": li.channel,
                "reference": li.reference,
                "price": _amt(li.price),
                "status": li.status,
                "listed_on": li.listed_on,
            }
            for li in d["listings"]
        ],
        "enquiries": [
            {"id": e.id, "contact_id": e.contact_id, "name": n, "status": e.status}
            for e, n in d["enquiries"]
        ],
        "site_visits": [
            {
                "id": v.id,
                "starts_at": a.starts_at,
                "status": a.status,
                "name": n,
                "outcome": v.outcome,
                "feedback": v.feedback,
            }
            for v, a, n in d["visits"]
        ],
        "offers": [
            {
                "id": o.id,
                "contact_id": o.contact_id,
                "name": n,
                "amount": _amt(o.amount),
                "status": o.status,
            }
            for o, n in d["offers"]
        ],
    }


@router.patch("/properties/{property_id}")
async def update_property(
    property_id: int,
    body: PropertyPatch,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE)),
):
    await _require_estate(actor)
    current = await _need_property(actor, property_id)
    changes = body.model_dump(exclude_unset=True)
    kind = changes.get("property_type", current.property_type)
    if "attributes" in changes or "property_type" in changes:
        _check_attributes(kind, changes.get("attributes", current.attributes))
    if "status" in changes and changes["status"] != current.status:
        if changes["status"] not in FORWARD[current.status]:
            raise HTTPException(
                status_code=409,
                detail=f"A {current.status} property cannot become {changes['status']}.",
            )
        _check_listable(
            {
                "status": changes["status"],
                "price": changes.get("price", current.price),
                "title": current.title,
            }
        )
    await _need_broker(actor, changes.get("assigned_broker_id"))
    if changes.get("seller_contact_id") is not None:
        await _need_contact(actor, changes["seller_contact_id"])
    try:
        prop = await db_client.crm_update(
            EstatePropertyModel, actor.organization_id, property_id, **changes
        )
    except Exception as e:
        raise HTTPException(
            status_code=409,
            detail="The seller or broker does not belong to this business.",
        ) from e
    return _property_out(prop)


class DocumentIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    kind: Literal[
        "title_deed",
        "sale_agreement",
        "tax_receipt",
        "approval",
        "floor_plan",
        "photo",
        "other",
    ] = "other"
    note: str | None = Field(default=None, max_length=300)
    reference: str | None = Field(default=None, max_length=300)


@router.post("/properties/{property_id}/documents", status_code=201)
async def add_document(
    property_id: int,
    body: DocumentIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE)),
):
    """Records that a document exists (and where it is kept). Files are not uploaded here."""
    await _require_estate(actor)
    prop = await _need_property(actor, property_id)
    documents = list(prop.documents or [])
    if len(documents) >= 50:
        raise HTTPException(
            status_code=409, detail="A property can hold up to 50 document records."
        )
    record = {
        "id": uuid.uuid4().hex[:12],
        "added_at": datetime.now().isoformat(timespec="seconds"),
        **body.model_dump(),
    }
    await db_client.crm_update(
        EstatePropertyModel,
        actor.organization_id,
        property_id,
        documents=[*documents, record],
    )
    return record


@router.delete("/properties/{property_id}/documents/{document_id}", status_code=204)
async def remove_document(
    property_id: int,
    document_id: str,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE)),
):
    await _require_estate(actor)
    prop = await _need_property(actor, property_id)
    documents = [d for d in (prop.documents or []) if d.get("id") != document_id]
    if len(documents) == len(prop.documents or []):
        raise HTTPException(status_code=404, detail="Document record not found.")
    await db_client.crm_update(
        EstatePropertyModel, actor.organization_id, property_id, documents=documents
    )


# ------------------------------------------------------------------------ listings


class ListingIn(BaseModel):
    channel: Literal["own", "99acres", "magicbricks", "housing", "other"] = "own"
    reference: str | None = Field(default=None, max_length=80)
    price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class ListingPatch(BaseModel):
    reference: str | None = Field(default=None, max_length=80)
    price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    status: Literal["active", "paused", "closed"] | None = None


@router.post("/properties/{property_id}/listings", status_code=201)
async def create_listing(
    property_id: int,
    body: ListingIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE)),
):
    await _require_estate(actor)
    prop = await _need_property(actor, property_id)
    if prop.status not in ("available", "under_offer"):
        raise HTTPException(
            status_code=409, detail="Only an available property can be listed."
        )
    listing = await db_client.crm_create(
        EstateListingModel,
        actor.organization_id,
        property_id=property_id,
        **body.model_dump(),
    )
    return {"id": listing.id, "channel": listing.channel, "status": listing.status}


@router.patch("/listings/{listing_id}")
async def update_listing(
    listing_id: int,
    body: ListingPatch,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE)),
):
    await _require_estate(actor)
    listing = await db_client.crm_update(
        EstateListingModel,
        actor.organization_id,
        listing_id,
        **body.model_dump(exclude_unset=True),
    )
    if listing is None:
        raise HTTPException(status_code=404, detail="Listing not found.")
    return {"id": listing.id, "status": listing.status, "price": _amt(listing.price)}


@router.get("/listings")
async def list_listings(
    status: Literal["active", "paused", "closed"] | None = None,
    actor: CrmActor = Depends(crm_actor(*VIEW)),
):
    await _require_estate(actor)
    where = [EstateListingModel.status == status] if status else []
    rows = await db_client.crm_list(
        EstateListingModel,
        actor.organization_id,
        *where,
        order_by=(EstateListingModel.id.desc(),),
        limit=300,
    )
    return [
        {
            "id": r.id,
            "property_id": r.property_id,
            "channel": r.channel,
            "reference": r.reference,
            "price": _amt(r.price),
            "status": r.status,
        }
        for r in rows
    ]


# ------------------------------------------------------------------------ enquiries


class EnquiryIn(BaseModel):
    contact_id: int
    property_id: int | None = None
    assigned_broker_id: int | None = None
    channel: str | None = Field(default=None, max_length=40)
    budget: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    notes: str | None = Field(default=None, max_length=2000)


class EnquiryPatch(BaseModel):
    status: EnquiryStatus | None = None
    assigned_broker_id: int | None = None
    property_id: int | None = None
    budget: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    notes: str | None = Field(default=None, max_length=2000)


def _enquiry_out(r: dict) -> dict:
    e = r["enquiry"]
    return {
        "id": e.id,
        "contact_id": e.contact_id,
        "name": r["name"],
        "phone": r["phone"],
        "property_id": e.property_id,
        "property": r["property"],
        "assigned_broker_id": e.assigned_broker_id,
        "broker": r["broker"],
        "status": e.status,
        "channel": e.channel,
        "budget": _amt(e.budget),
        "notes": e.notes,
        "created_at": e.created_at,
    }


@router.get("/enquiries")
async def list_enquiries(
    status: EnquiryStatus | None = None,
    property_id: int | None = None,
    broker_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    actor: CrmActor = Depends(crm_actor(*VIEW)),
):
    await _require_estate(actor)
    rows, total = await db_client.estate_list_enquiries(
        actor.organization_id,
        actor.scope,
        status=status,
        property_id=property_id,
        broker_id=broker_id,
        limit=page_size,
        offset=(page - 1) * page_size,
    )
    return {
        "items": [_enquiry_out(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/enquiries", status_code=201)
async def create_enquiry(
    body: EnquiryIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_LEADS_MANAGE, P.CRM_CONTACTS_MANAGE)),
):
    await _require_estate(actor)
    await _need_contact(actor, body.contact_id)
    await _need_property(actor, body.property_id)
    await _need_broker(actor, body.assigned_broker_id)
    enquiry = await db_client.crm_create(
        EstateEnquiryModel,
        actor.organization_id,
        created_by_user_id=actor.user_id,
        **body.model_dump(),
    )
    await db_client.add_crm_activity(
        actor.organization_id,
        contact_id=body.contact_id,
        **_by(actor).activity("note", "Property enquiry recorded"),
    )
    return {"id": enquiry.id, "status": enquiry.status}


@router.patch("/enquiries/{enquiry_id}")
async def update_enquiry(
    enquiry_id: int,
    body: EnquiryPatch,
    actor: CrmActor = Depends(crm_actor(P.CRM_LEADS_MANAGE, P.CRM_CONTACTS_MANAGE)),
):
    await _require_estate(actor)
    current = await db_client.crm_get(
        EstateEnquiryModel, actor.organization_id, enquiry_id
    )
    if current is None:
        raise HTTPException(status_code=404, detail="Enquiry not found.")
    await _need_contact(actor, current.contact_id)
    changes = body.model_dump(exclude_unset=True)
    await _need_property(actor, changes.get("property_id"))
    await _need_broker(actor, changes.get("assigned_broker_id"))
    updated = await db_client.crm_update(
        EstateEnquiryModel, actor.organization_id, enquiry_id, **changes
    )
    if "status" in changes and changes["status"] != current.status:
        await db_client.add_crm_activity(
            actor.organization_id,
            contact_id=current.contact_id,
            **_by(actor).activity(
                "status_change", f"Enquiry {current.status} to {changes['status']}"
            ),
        )
    return {"id": updated.id, "status": updated.status}


# ------------------------------------------------------------------------ site visits


class VisitIn(BaseModel):
    property_id: int
    contact_id: int
    enquiry_id: int | None = None
    broker_id: int | None = None
    starts_at: datetime
    ends_at: datetime
    notes: str | None = Field(default=None, max_length=2000)


class VisitPatch(BaseModel):
    status: Literal["completed", "cancelled", "no_show"] | None = None
    feedback: str | None = Field(default=None, max_length=4000)
    outcome: (
        Literal["interested", "not_interested", "thinking", "offer_made"] | None
    ) = None


def _visit_out(r: dict) -> dict:
    v, a = r["visit"], r["appointment"]
    return {
        "id": v.id,
        "appointment_id": a.id,
        "property_id": v.property_id,
        "property": r["property"],
        "contact_id": a.contact_id,
        "name": r["name"],
        "phone": r["phone"],
        "broker_id": a.staff_id,
        "broker": r["broker"],
        "starts_at": a.starts_at,
        "ends_at": a.ends_at,
        "status": a.status,
        "outcome": v.outcome,
        "feedback": v.feedback,
    }


@router.get("/site-visits")
async def list_visits(
    start: datetime | None = Query(default=None, alias="from"),
    end: datetime | None = Query(default=None, alias="to"),
    property_id: int | None = None,
    broker_id: int | None = None,
    status: Literal["booked", "completed", "cancelled", "no_show"] | None = None,
    actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_VIEW, *VIEW)),
):
    await _require_estate(actor)
    rows = await db_client.estate_list_visits(
        actor.organization_id,
        actor.scope,
        start=start,
        end=end,
        property_id=property_id,
        broker_id=broker_id,
        status=status,
    )
    return [_visit_out(r) for r in rows]


@router.post("/site-visits", status_code=201)
async def book_visit(
    body: VisitIn, actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_MANAGE))
):
    await _require_estate(actor)
    prop = await _need_property(actor, body.property_id)
    if prop.status not in ("available", "under_offer"):
        raise HTTPException(
            status_code=409, detail="Only an available property can be visited."
        )
    if body.enquiry_id is not None:
        enquiry = await db_client.crm_get(
            EstateEnquiryModel, actor.organization_id, body.enquiry_id
        )
        if enquiry is None or enquiry.contact_id != body.contact_id:
            raise HTTPException(
                status_code=404, detail="Enquiry not found for this buyer."
            )
    broker_id = body.broker_id or prop.assigned_broker_id
    try:
        appointment = await operations.book_appointment(
            actor.organization_id,
            _by(actor),
            actor.scope,
            contact_id=body.contact_id,
            starts_at=body.starts_at,
            ends_at=body.ends_at,
            kind="site_visit",
            title=f"Site visit: {prop.title}"[:200],
            staff_id=broker_id,
            location=(prop.address or prop.locality or "")[:200] or None,
            notes=body.notes,
        )
    except CrmError as e:
        raise _http(e)
    try:
        visit = await db_client.crm_create(
            EstateSiteVisitModel,
            actor.organization_id,
            appointment_id=appointment.id,
            property_id=prop.id,
            enquiry_id=body.enquiry_id,
        )
    except Exception as e:
        await db_client.crm_update(
            CrmAppointmentModel,
            actor.organization_id,
            appointment.id,
            status="cancelled",
        )
        raise HTTPException(
            status_code=409, detail="Could not record the visit."
        ) from e
    if body.enquiry_id is not None:
        await db_client.crm_update(
            EstateEnquiryModel,
            actor.organization_id,
            body.enquiry_id,
            status="visit_scheduled",
        )
    return {
        "id": visit.id,
        "appointment_id": appointment.id,
        "starts_at": appointment.starts_at,
    }


@router.patch("/site-visits/{visit_id}")
async def update_visit(
    visit_id: int,
    body: VisitPatch,
    actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_MANAGE)),
):
    await _require_estate(actor)
    visit = await db_client.crm_get(
        EstateSiteVisitModel, actor.organization_id, visit_id
    )
    if visit is None:
        raise HTTPException(status_code=404, detail="Site visit not found.")
    appointment = await db_client.crm_get(
        CrmAppointmentModel, actor.organization_id, visit.appointment_id
    )
    await _need_contact(actor, appointment.contact_id)
    changes = body.model_dump(exclude_unset=True)
    if "status" in changes:
        if appointment.status != "booked":
            raise HTTPException(
                status_code=409, detail=f"This visit is already {appointment.status}."
            )
        await db_client.crm_update(
            CrmAppointmentModel,
            actor.organization_id,
            appointment.id,
            status=changes.pop("status"),
        )
    if changes:
        visit = await db_client.crm_update(
            EstateSiteVisitModel, actor.organization_id, visit_id, **changes
        )
    return {"id": visit.id, "outcome": visit.outcome}


# ------------------------------------------------------------------------ offers


class OfferIn(BaseModel):
    property_id: int
    contact_id: int
    enquiry_id: int | None = None
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    notes: str | None = Field(default=None, max_length=2000)


class OfferPatch(BaseModel):
    status: Literal["countered", "accepted", "rejected", "withdrawn"] | None = None
    amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    notes: str | None = Field(default=None, max_length=2000)


@router.get("/offers")
async def list_offers(
    property_id: int | None = None,
    status: Literal["submitted", "countered", "accepted", "rejected", "withdrawn"]
    | None = None,
    actor: CrmActor = Depends(crm_actor(*VIEW)),
):
    await _require_estate(actor)
    where = []
    if property_id:
        where.append(EstateOfferModel.property_id == property_id)
    if status:
        where.append(EstateOfferModel.status == status)
    rows = await db_client.crm_list(
        EstateOfferModel,
        actor.organization_id,
        *where,
        order_by=(EstateOfferModel.id.desc(),),
        limit=300,
    )
    return [
        {
            "id": o.id,
            "property_id": o.property_id,
            "contact_id": o.contact_id,
            "amount": _amt(o.amount),
            "status": o.status,
            "notes": o.notes,
        }
        for o in rows
    ]


@router.post("/offers", status_code=201)
async def create_offer(
    body: OfferIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_LEADS_MANAGE, P.CRM_CONTACTS_MANAGE)),
):
    await _require_estate(actor)
    prop = await _need_property(actor, body.property_id)
    await _need_contact(actor, body.contact_id)
    if prop.status not in ("available", "under_offer"):
        raise HTTPException(
            status_code=409, detail="Offers are taken only on an available property."
        )
    offer = await db_client.crm_create(
        EstateOfferModel,
        actor.organization_id,
        created_by_user_id=actor.user_id,
        **body.model_dump(),
    )
    await db_client.add_crm_activity(
        actor.organization_id,
        contact_id=body.contact_id,
        **_by(actor).activity("note", f"Offer of {_amt(body.amount)} on {prop.title}"),
    )
    return {"id": offer.id, "status": offer.status}


@router.patch("/offers/{offer_id}")
async def update_offer(
    offer_id: int,
    body: OfferPatch,
    actor: CrmActor = Depends(crm_actor(P.CRM_LEADS_MANAGE, P.CRM_CONTACTS_MANAGE)),
):
    await _require_estate(actor)
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="Nothing to change.")
    try:
        offer = await db_client.estate_change_offer(
            actor.organization_id,
            offer_id,
            status=changes.get("status"),
            amount=changes.get("amount"),
            notes=changes.get("notes"),
        )
    except (GymConflict, GymNotFound) as e:
        raise _guard(e)
    await db_client.add_crm_activity(
        actor.organization_id,
        contact_id=offer.contact_id,
        **_by(actor).activity("note", f"Offer {offer.status}: {_amt(offer.amount)}"),
    )
    return {"id": offer.id, "status": offer.status, "amount": _amt(offer.amount)}


# ------------------------------------------------------------------------ brokers, dashboard


@router.get("/brokers")
async def brokers(actor: CrmActor = Depends(crm_actor(*VIEW))):
    await _require_estate(actor)
    staff = await db_client.crm_list(
        CrmStaffModel, actor.organization_id, order_by=(CrmStaffModel.name,)
    )
    props = await db_client.crm_list(
        EstatePropertyModel, actor.organization_id, limit=5000
    )
    enq = await db_client.crm_list(
        EstateEnquiryModel, actor.organization_id, limit=5000
    )
    out = []
    for s in staff:
        out.append(
            {
                "id": s.id,
                "name": s.name,
                "job_title": s.job_title,
                "phone": s.phone,
                "active": s.active,
                "properties": sum(1 for p in props if p.assigned_broker_id == s.id),
                "open_enquiries": sum(
                    1
                    for e in enq
                    if e.assigned_broker_id == s.id
                    and e.status
                    in ("new", "contacted", "visit_scheduled", "negotiating")
                ),
            }
        )
    return out


@router.get("/overview")
async def overview(
    start: date | None = Query(default=None, alias="from"),
    end: date | None = Query(default=None, alias="to"),
    actor: CrmActor = Depends(crm_actor(*VIEW)),
):
    await _require_estate(actor)
    tz = await availability.organization_tz(actor.organization_id)
    today = datetime.now(tz).date()
    last = end or today
    first = start or today.replace(day=1)
    if first > last:
        raise HTTPException(
            status_code=400, detail="The start date is after the end date."
        )
    if (last - first).days > 366:
        raise HTTPException(status_code=400, detail="Choose a period of up to a year.")
    data = await db_client.estate_overview(
        actor.organization_id,
        actor.scope,
        now=datetime.now(tz),
        first=datetime.combine(first, time.min, tzinfo=tz),
        last=datetime.combine(last + timedelta(days=1), time.min, tzinfo=tz),
    )
    data["open_offers_value"] = _amt(data["open_offers_value"])
    data["period"] = {"from": first, "to": last}
    return data
