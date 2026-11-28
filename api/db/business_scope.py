"""Session hooks that keep every business-owned query inside one business.

Installed once on SQLAlchemy's ``Session`` (every ``AsyncSession`` wraps one):

* a SELECT, UPDATE or DELETE that touches a business-owned table gets
  ``business_id = <current business>`` added, whatever code wrote the query;
* a new row is stamped with the current business, or refused if it names another one;
* an existing row cannot be moved to another business through the ORM;
* touching a business-owned table with no business set raises ``BusinessContextError``.

Raw ``text()`` SQL is not covered; the CRM data layer uses none (a test greps for it).
``api.db.business_context.unscoped()`` is the explicit opt-out for internal jobs.
"""

from __future__ import annotations

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session, with_loader_criteria
from sqlalchemy.sql.util import find_tables

from api.db.business_context import (
    BusinessContextError,
    current_business_id,
    is_unscoped,
)
from api.db.crm_models import SCOPED_TABLES

_SCOPED_BY_TABLE = {model.__table__: model for model in SCOPED_TABLES}
_SCOPED_MODELS = tuple(SCOPED_TABLES)


def scoped_table_names() -> set[str]:
    return {t.name for t in _SCOPED_BY_TABLE}


@event.listens_for(Session, "do_orm_execute")
def _scope_statements(state) -> None:
    if is_unscoped():
        return
    statement = state.statement
    if state.is_insert:
        return  # new rows are stamped in before_flush; a Core insert must carry its own business_id
    tables = find_tables(
        statement, include_joins=False, include_selects=True, include_crud=True
    )
    touched = [_SCOPED_BY_TABLE[t] for t in tables if t in _SCOPED_BY_TABLE]
    if not touched:
        return
    business_id = current_business_id()
    if business_id is None:
        names = ", ".join(sorted(m.__tablename__ for m in touched))
        raise BusinessContextError(
            f"{names} is business-owned; run it inside use_business(...) or unscoped()"
        )
    if state.is_select:
        state.statement = statement.options(
            *(
                with_loader_criteria(
                    model,
                    model.business_id == business_id,
                    include_aliases=True,
                )
                for model in touched
            )
        )
    elif state.is_update or state.is_delete:
        table = statement.table
        if table in _SCOPED_BY_TABLE:
            state.statement = statement.where(table.c.business_id == business_id)


@event.listens_for(Session, "before_flush")
def _stamp_and_guard(session, flush_context, instances) -> None:
    if is_unscoped():
        return
    business_id = current_business_id()
    for obj in session.new:
        if not isinstance(obj, _SCOPED_MODELS):
            continue
        if business_id is None:
            if obj.business_id is None:
                raise BusinessContextError(
                    f"{type(obj).__name__} is business-owned; set the business first"
                )
            continue
        if obj.business_id is None:
            obj.business_id = business_id
        elif obj.business_id != business_id:
            raise BusinessContextError(
                f"{type(obj).__name__} names business {obj.business_id} "
                f"inside business {business_id}"
            )
    for obj in session.dirty:
        if (
            isinstance(obj, _SCOPED_MODELS)
            and inspect(obj).attrs.business_id.history.has_changes()
        ):
            raise BusinessContextError(
                f"{type(obj).__name__} cannot be moved to another business"
            )
