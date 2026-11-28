"""Handing over ownership must never leave an organization without an owner."""


async def _owner_and_org(db_session, slug: str):
    owner, _ = await db_session.get_or_create_user_by_provider_id(f"{slug}_owner")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        f"{slug}_org", owner.id
    )
    await db_session.add_user_to_organization(owner.id, org.id, role="owner")
    return owner, org


async def test_transfer_to_a_member_swaps_roles(db_session):
    owner, org = await _owner_and_org(db_session, "transfer_ok")
    member, _ = await db_session.get_or_create_user_by_provider_id("transfer_ok_m")
    await db_session.add_user_to_organization(member.id, org.id, role="developer")

    assert await db_session.transfer_organization_ownership(org.id, owner.id, member.id)

    assert await db_session.get_organization_member_role(member.id, org.id) == "owner"
    assert await db_session.get_organization_member_role(owner.id, org.id) == "admin"


async def test_transfer_to_a_removed_member_keeps_the_owner(db_session):
    owner, org = await _owner_and_org(db_session, "transfer_gone")
    gone, _ = await db_session.get_or_create_user_by_provider_id("transfer_gone_m")

    assert not await db_session.transfer_organization_ownership(
        org.id, owner.id, gone.id
    )

    assert await db_session.get_organization_member_role(owner.id, org.id) == "owner"
