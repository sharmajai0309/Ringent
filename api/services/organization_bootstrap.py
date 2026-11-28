"""Per-organization bootstrap hook.

Organizations are provisioned entirely locally: model services are configured
by the organization itself (bring-your-own-key) and telephony is connected by
the organization's own provider credentials. Nothing is minted on, or reported
to, any external platform when an organization is created or signs in.

The hook is kept so auth call sites have a single place to add future local
provisioning steps; today it has nothing to do.
"""


async def ensure_organization_bootstrapped(
    organization_id: int,
    *,
    created_by: str,
) -> bool:
    """Ensure the organization is ready for use. Never raises.

    Returns True when the organization is fully provisioned.
    """
    return True
