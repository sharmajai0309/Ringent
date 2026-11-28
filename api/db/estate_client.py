"""Real-estate reads and the few writes that must be one transaction (offers change the
property's status). Plain create/get/update/delete go through the generic ``crm_*``
helpers, which run inside the current business (api/db/business_scope.py)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from api.db.base_client import BaseDBClient
from api.db.crm_client import RecordScope, _contact_scope
from api.db.crm_models import CrmAppointmentModel, CrmContactModel, CrmStaffModel
from api.db.estate_models import (
    EstateEnquiryModel,
    EstateListingModel,
    EstateOfferModel,
    EstatePartyModel,
    EstatePropertyModel,
    EstateSiteVisitModel,
)
from api.db.gym_client import GymConflict, GymNotFound  # same two small error types

OFFER_FINAL = ("accepted", "rejected", "withdrawn")


class EstateClient(BaseDBClient):
    # ------------------------------------------------------------------ parties

    async def estate_list_parties(
        self,
        organization_id: int,
        scope: RecordScope,
        *,
        role: str,
        q: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        P, C = EstatePartyModel, CrmContactModel
        conditions = [
            C.organization_id == organization_id,
            C.deleted_at.is_(None),
            P.roles.contains([role]),
        ]
        if scope.assigned_only:
            conditions.append(_contact_scope(scope))
        if q:
            like = f"%{q.strip()}%"
            conditions.append(
                or_(C.name.ilike(like), C.phone.ilike(like), C.email.ilike(like))
            )
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count())
                    .select_from(P)
                    .join(C, C.id == P.contact_id)
                    .where(*conditions)
                )
            ).scalar_one()
            rows = (
                await session.execute(
                    select(P, C.name, C.phone, C.email)
                    .join(C, C.id == P.contact_id)
                    .where(*conditions)
                    .order_by(C.name, P.id)
                    .limit(limit)
                    .offset(offset)
                )
            ).all()
            return [
                {"party": p, "name": n, "phone": ph, "email": e} for p, n, ph, e in rows
            ], total

    async def estate_get_party(
        self, organization_id: int, contact_id: int
    ) -> EstatePartyModel | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(EstatePartyModel).where(
                        EstatePartyModel.organization_id == organization_id,
                        EstatePartyModel.contact_id == contact_id,
                    )
                )
            ).scalar_one_or_none()

    async def estate_upsert_party(
        self, organization_id: int, contact_id: int, **values: Any
    ) -> EstatePartyModel:
        async with self.async_session() as session:
            party = (
                await session.execute(
                    select(EstatePartyModel)
                    .where(EstatePartyModel.contact_id == contact_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if party is None:
                party = EstatePartyModel(
                    organization_id=organization_id, contact_id=contact_id, roles=[]
                )
                session.add(party)
            for key, value in values.items():
                setattr(party, key, value)
            try:
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                raise GymConflict(
                    "The budget minimum is above the maximum, or the contact is not in this business."
                ) from e
            await session.refresh(party)
            return party

    # ------------------------------------------------------------------ properties

    async def estate_list_properties(
        self,
        organization_id: int,
        *,
        q: str | None = None,
        status: str | None = None,
        property_type: str | None = None,
        purpose: str | None = None,
        city: str | None = None,
        locality: str | None = None,
        min_price: Decimal | None = None,
        max_price: Decimal | None = None,
        bedrooms: int | None = None,
        broker_id: int | None = None,
        seller_id: int | None = None,
        sort: str = "newest",
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        E = EstatePropertyModel
        conditions = [E.organization_id == organization_id]
        if q:
            like = f"%{q.strip()}%"
            conditions.append(
                or_(
                    E.title.ilike(like),
                    E.locality.ilike(like),
                    E.address.ilike(like),
                    E.city.ilike(like),
                )
            )
        for column, value in (
            (E.status, status),
            (E.property_type, property_type),
            (E.purpose, purpose),
            (E.bedrooms, bedrooms),
            (E.assigned_broker_id, broker_id),
            (E.seller_contact_id, seller_id),
        ):
            if value is not None:
                conditions.append(column == value)
        if city:
            conditions.append(E.city.ilike(city.strip()))
        if locality:
            conditions.append(E.locality.ilike(f"%{locality.strip()}%"))
        if min_price is not None:
            conditions.append(E.price >= min_price)
        if max_price is not None:
            conditions.append(E.price <= max_price)
        order = {
            "newest": (E.id.desc(),),
            "price_asc": (E.price.asc().nulls_last(), E.id),
            "price_desc": (E.price.desc().nulls_last(), E.id),
            "title": (E.title, E.id),
        }.get(sort, (E.id.desc(),))
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count()).select_from(E).where(*conditions)
                )
            ).scalar_one()
            rows = (
                await session.execute(
                    select(E, CrmStaffModel.name, CrmContactModel.name)
                    .outerjoin(CrmStaffModel, CrmStaffModel.id == E.assigned_broker_id)
                    .outerjoin(
                        CrmContactModel, CrmContactModel.id == E.seller_contact_id
                    )
                    .where(*conditions)
                    .order_by(*order)
                    .limit(limit)
                    .offset(offset)
                )
            ).all()
            return [
                {"property": p, "broker": b, "seller": s} for p, b, s in rows
            ], total

    async def estate_property_detail(
        self, organization_id: int, property_id: int
    ) -> dict | None:
        E = EstatePropertyModel
        async with self.async_session() as session:
            prop = (
                await session.execute(
                    select(E).where(
                        E.id == property_id, E.organization_id == organization_id
                    )
                )
            ).scalar_one_or_none()
            if prop is None:
                return None
            seller = (
                await session.get(CrmContactModel, prop.seller_contact_id)
                if prop.seller_contact_id
                else None
            )
            broker = (
                await session.get(CrmStaffModel, prop.assigned_broker_id)
                if prop.assigned_broker_id
                else None
            )
            listings = (
                (
                    await session.execute(
                        select(EstateListingModel)
                        .where(EstateListingModel.property_id == prop.id)
                        .order_by(EstateListingModel.id.desc())
                    )
                )
                .scalars()
                .all()
            )
            enquiries = (
                await session.execute(
                    select(EstateEnquiryModel, CrmContactModel.name)
                    .join(
                        CrmContactModel,
                        CrmContactModel.id == EstateEnquiryModel.contact_id,
                    )
                    .where(EstateEnquiryModel.property_id == prop.id)
                    .order_by(EstateEnquiryModel.id.desc())
                    .limit(50)
                )
            ).all()
            visits = (
                await session.execute(
                    select(
                        EstateSiteVisitModel, CrmAppointmentModel, CrmContactModel.name
                    )
                    .join(
                        CrmAppointmentModel,
                        CrmAppointmentModel.id == EstateSiteVisitModel.appointment_id,
                    )
                    .join(
                        CrmContactModel,
                        CrmContactModel.id == CrmAppointmentModel.contact_id,
                    )
                    .where(EstateSiteVisitModel.property_id == prop.id)
                    .order_by(CrmAppointmentModel.starts_at.desc())
                    .limit(50)
                )
            ).all()
            offers = (
                await session.execute(
                    select(EstateOfferModel, CrmContactModel.name)
                    .join(
                        CrmContactModel,
                        CrmContactModel.id == EstateOfferModel.contact_id,
                    )
                    .where(EstateOfferModel.property_id == prop.id)
                    .order_by(EstateOfferModel.id.desc())
                    .limit(50)
                )
            ).all()
            return {
                "property": prop,
                "seller": seller,
                "broker": broker,
                "listings": list(listings),
                "enquiries": enquiries,
                "visits": visits,
                "offers": offers,
            }

    # ------------------------------------------------------------------ enquiries

    async def estate_list_enquiries(
        self,
        organization_id: int,
        scope: RecordScope,
        *,
        status: str | None = None,
        property_id: int | None = None,
        broker_id: int | None = None,
        contact_id: int | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        E, C = EstateEnquiryModel, CrmContactModel
        conditions = [E.organization_id == organization_id, C.deleted_at.is_(None)]
        for column, value in (
            (E.status, status),
            (E.property_id, property_id),
            (E.assigned_broker_id, broker_id),
            (E.contact_id, contact_id),
        ):
            if value is not None:
                conditions.append(column == value)
        if scope.assigned_only:
            conditions.append(_contact_scope(scope))
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count())
                    .select_from(E)
                    .join(C, C.id == E.contact_id)
                    .where(*conditions)
                )
            ).scalar_one()
            rows = (
                await session.execute(
                    select(
                        E,
                        C.name,
                        C.phone,
                        EstatePropertyModel.title,
                        CrmStaffModel.name,
                    )
                    .join(C, C.id == E.contact_id)
                    .outerjoin(
                        EstatePropertyModel, EstatePropertyModel.id == E.property_id
                    )
                    .outerjoin(CrmStaffModel, CrmStaffModel.id == E.assigned_broker_id)
                    .where(*conditions)
                    .order_by(E.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
            ).all()
            return (
                [
                    {"enquiry": e, "name": n, "phone": ph, "property": t, "broker": b}
                    for e, n, ph, t, b in rows
                ],
                total,
            )

    # ------------------------------------------------------------------ site visits

    async def estate_list_visits(
        self,
        organization_id: int,
        scope: RecordScope,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        property_id: int | None = None,
        broker_id: int | None = None,
        status: str | None = None,
    ) -> list[dict]:
        V, A, C = EstateSiteVisitModel, CrmAppointmentModel, CrmContactModel
        conditions = [V.organization_id == organization_id]
        if start:
            conditions.append(A.starts_at >= start)
        if end:
            conditions.append(A.starts_at < end)
        if property_id:
            conditions.append(V.property_id == property_id)
        if broker_id:
            conditions.append(A.staff_id == broker_id)
        if status:
            conditions.append(A.status == status)
        if scope.assigned_only:
            conditions.append(_contact_scope(scope))
        async with self.async_session() as session:
            rows = (
                await session.execute(
                    select(
                        V,
                        A,
                        C.name,
                        C.phone,
                        EstatePropertyModel.title,
                        CrmStaffModel.name,
                    )
                    .join(A, A.id == V.appointment_id)
                    .join(C, C.id == A.contact_id)
                    .join(EstatePropertyModel, EstatePropertyModel.id == V.property_id)
                    .outerjoin(CrmStaffModel, CrmStaffModel.id == A.staff_id)
                    .where(*conditions)
                    .order_by(A.starts_at.desc())
                    .limit(300)
                )
            ).all()
            return [
                {
                    "visit": v,
                    "appointment": a,
                    "name": n,
                    "phone": ph,
                    "property": t,
                    "broker": b,
                }
                for v, a, n, ph, t, b in rows
            ]

    # ------------------------------------------------------------------ offers

    async def estate_change_offer(
        self,
        organization_id: int,
        offer_id: int,
        *,
        status: str | None,
        amount: Decimal | None,
        notes: str | None,
    ) -> EstateOfferModel:
        """Move an offer along. Accepting one puts the property under offer and rejects
        the other open offers is NOT done: the owner decides each, so only the accepted
        offer changes the property."""
        async with self.async_session() as session:
            offer = (
                await session.execute(
                    select(EstateOfferModel)
                    .where(
                        EstateOfferModel.id == offer_id,
                        EstateOfferModel.organization_id == organization_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if offer is None:
                raise GymNotFound("Offer not found.")
            if offer.status in OFFER_FINAL:
                raise GymConflict(f"This offer is already {offer.status}.")
            prop = (
                await session.execute(
                    select(EstatePropertyModel)
                    .where(EstatePropertyModel.id == offer.property_id)
                    .with_for_update()
                )
            ).scalar_one()
            if amount is not None:
                offer.amount = amount
                if status is None:
                    status = "countered"
            if notes is not None:
                offer.notes = notes
            if status is not None:
                if status == "accepted":
                    if prop.status in ("sold", "rented", "withdrawn"):
                        raise GymConflict(
                            f"This property is {prop.status}; it cannot take an accepted offer."
                        )
                    prop.status = "under_offer"
                offer.status = status
            await session.commit()
            await session.refresh(offer)
            return offer

    # ------------------------------------------------------------------ dashboard

    async def estate_overview(
        self,
        organization_id: int,
        scope: RecordScope,
        *,
        now: datetime,
        first: datetime,
        last: datetime,
    ) -> dict:
        E, N, V, A, O = (
            EstatePropertyModel,
            EstateEnquiryModel,
            EstateSiteVisitModel,
            CrmAppointmentModel,
            EstateOfferModel,
        )
        C = CrmContactModel
        contact_ok = [C.organization_id == organization_id, C.deleted_at.is_(None)]
        if scope.assigned_only:
            contact_ok.append(_contact_scope(scope))
        async with self.async_session() as session:
            by_status = dict(
                (
                    await session.execute(
                        select(E.status, func.count())
                        .where(E.organization_id == organization_id)
                        .group_by(E.status)
                    )
                ).all()
            )
            enquiries = dict(
                (
                    await session.execute(
                        select(N.status, func.count())
                        .join(C, C.id == N.contact_id)
                        .where(
                            N.organization_id == organization_id,
                            *contact_ok[1:],
                            N.created_at >= first,
                            N.created_at < last,
                        )
                        .group_by(N.status)
                    )
                ).all()
            )
            open_enquiries = (
                await session.execute(
                    select(func.count())
                    .select_from(N)
                    .join(C, C.id == N.contact_id)
                    .where(
                        N.organization_id == organization_id,
                        *contact_ok[1:],
                        N.status.in_(
                            ("new", "contacted", "visit_scheduled", "negotiating")
                        ),
                    )
                )
            ).scalar_one()
            visits_upcoming = (
                await session.execute(
                    select(func.count())
                    .select_from(V)
                    .join(A, A.id == V.appointment_id)
                    .join(C, C.id == A.contact_id)
                    .where(
                        V.organization_id == organization_id,
                        *contact_ok[1:],
                        A.status == "booked",
                        A.starts_at >= now,
                    )
                )
            ).scalar_one()
            visits_done = (
                await session.execute(
                    select(func.count())
                    .select_from(V)
                    .join(A, A.id == V.appointment_id)
                    .join(C, C.id == A.contact_id)
                    .where(
                        V.organization_id == organization_id,
                        *contact_ok[1:],
                        A.status == "completed",
                        A.starts_at >= first,
                        A.starts_at < last,
                    )
                )
            ).scalar_one()
            open_offers = (
                await session.execute(
                    select(func.count(), func.coalesce(func.sum(O.amount), 0)).where(
                        O.organization_id == organization_id,
                        O.status.in_(("submitted", "countered")),
                    )
                )
            ).one()
            buyers = (
                await session.execute(
                    select(func.count())
                    .select_from(EstatePartyModel)
                    .where(EstatePartyModel.roles.contains(["buyer"]))
                )
            ).scalar_one()
            sellers = (
                await session.execute(
                    select(func.count())
                    .select_from(EstatePartyModel)
                    .where(EstatePartyModel.roles.contains(["seller"]))
                )
            ).scalar_one()
            return {
                "properties_by_status": by_status,
                "properties_total": sum(by_status.values()),
                "enquiries_in_period": enquiries,
                "open_enquiries": open_enquiries,
                "upcoming_site_visits": visits_upcoming,
                "site_visits_completed_in_period": visits_done,
                "open_offers": open_offers[0],
                "open_offers_value": open_offers[1],
                "buyers": buyers,
                "sellers": sellers,
            }
