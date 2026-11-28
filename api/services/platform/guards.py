"""Plan checks as HTTP errors, for routes and services that create things."""

from fastapi import HTTPException

from api.services.platform import plans


def to_http(error: plans.PlanError) -> HTTPException:
    return HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    )


async def ensure_agent_slot(organization_id: int | None) -> None:
    if organization_id is None:
        return
    try:
        await plans.assert_can_add_agent(organization_id)
    except plans.PlanError as e:
        raise to_http(e) from e


async def ensure_integration(organization_id: int, provider: str) -> None:
    try:
        await plans.assert_integration_allowed(organization_id, provider)
    except plans.PlanError as e:
        raise to_http(e) from e


async def ensure_storage(organization_id: int, extra_bytes: int) -> None:
    try:
        await plans.assert_can_store(organization_id, extra_bytes)
    except plans.PlanError as e:
        raise to_http(e) from e
