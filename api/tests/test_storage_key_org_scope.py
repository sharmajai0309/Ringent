"""Storage keys come from the client, so each reader must check the org prefix.

Without the check one organization can point a knowledge base document, a
campaign source, a recording or an ambient noise file at another
organization's object and have the platform read it back to them.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.services.campaign.sources.csv import CSVSyncService
from api.services.knowledge_base_content import (
    DocumentNotEditableError,
    read_document_content,
)
from api.services.pipecat.audio_mixer import ambient_noise_config_for
from api.services.storage import storage_key_belongs_to_org


async def _make_user(db_session, slug: str):
    user, _ = await db_session.get_or_create_user_by_provider_id(f"{slug}_user")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        f"{slug}_org", user.id
    )
    await db_session.update_user_selected_organization(user.id, org.id)
    return await db_session.get_user_by_id(user.id)


@pytest.mark.parametrize(
    "key, expected",
    [
        ("campaigns/7/a.csv", True),
        ("campaigns/70/a.csv", False),
        ("campaigns/8/a.csv", False),
        ("knowledge_base/7/a.csv", False),
        ("campaigns/7/../8/a.csv", False),
        ("recordings/123.wav", False),
        ("", False),
    ],
)
def test_storage_key_belongs_to_org(key, expected):
    assert storage_key_belongs_to_org(key, "campaigns", 7) is expected


async def test_csv_source_of_another_org_is_never_fetched():
    with patch("api.services.campaign.sources.csv.storage_fs") as fs:
        fs.aget_signed_url = AsyncMock()

        result = await CSVSyncService().validate_source("campaigns/8/leads.csv", 7)

        assert not result.is_valid
        fs.aget_signed_url.assert_not_called()


async def test_campaign_sync_refuses_source_of_another_org():
    campaign = SimpleNamespace(source_id="campaigns/8/leads.csv", organization_id=7)
    with (
        patch("api.services.campaign.sources.csv.storage_fs") as fs,
        patch("api.services.campaign.sources.csv.db_client") as db,
    ):
        fs.aget_signed_url = AsyncMock()
        db.get_campaign_by_id = AsyncMock(return_value=campaign)

        with pytest.raises(ValueError):
            await CSVSyncService().sync_source_data(campaign_id=1)

        fs.aget_signed_url.assert_not_called()


async def test_process_document_rejects_key_of_another_org(
    test_client_factory, db_session
):
    user = await _make_user(db_session, "kb_scope")
    other_org = user.selected_organization_id + 1

    with patch(
        "api.routes.knowledge_base.enqueue_document_processing", new=AsyncMock()
    ) as enqueue:
        async with test_client_factory(user) as client:
            response = await client.post(
                "/api/v1/knowledge-base/process-document",
                json={
                    "document_uuid": "11111111-1111-1111-1111-111111111111",
                    "s3_key": f"knowledge_base/{other_org}/x/secret.txt",
                },
            )

    assert response.status_code == 403
    enqueue.assert_not_called()


async def test_document_with_foreign_key_cannot_be_read(db_session):
    user = await _make_user(db_session, "kb_scope_read")
    other_org = user.selected_organization_id + 1
    document = await db_session.create_document(
        organization_id=user.selected_organization_id,
        created_by=user.id,
        filename="secret.txt",
        file_size_bytes=1,
        file_hash="h",
        mime_type="text/plain",
        custom_metadata={"s3_key": f"knowledge_base/{other_org}/x/secret.txt"},
    )

    with patch("api.services.knowledge_base_content.storage_fs") as fs:
        fs.adownload_file = AsyncMock()
        with pytest.raises(DocumentNotEditableError):
            await read_document_content(document)
        fs.adownload_file.assert_not_called()


async def test_create_recording_rejects_key_of_another_org(
    test_client_factory, db_session
):
    user = await _make_user(db_session, "rec_scope")
    other_org = user.selected_organization_id + 1

    async with test_client_factory(user) as client:
        response = await client.post(
            "/api/v1/workflow-recordings/",
            json={
                "recordings": [
                    {
                        "recording_id": "stolen",
                        "transcript": "hello",
                        "storage_key": f"recordings/{other_org}/abc/call.wav",
                    }
                ]
            },
        )

    assert response.status_code == 403
    assert (
        await db_session.get_recording_by_recording_id(
            "stolen", user.selected_organization_id
        )
        is None
    )


def test_ambient_noise_file_of_another_org_falls_back_to_default():
    def workflow(key):
        return SimpleNamespace(
            organization_id=7,
            workflow_configurations={
                "ambient_noise_configuration": {
                    "enabled": True,
                    "volume": 0.5,
                    "storage_key": key,
                    "storage_backend": "minio",
                }
            },
        )

    own = ambient_noise_config_for(workflow("ambient-noise/7/3/office.wav"))
    foreign = ambient_noise_config_for(workflow("recordings/42.wav"))

    assert own["storage_key"] == "ambient-noise/7/3/office.wav"
    assert foreign == {"enabled": True, "volume": 0.5, "storage_backend": "minio"}
    assert (
        ambient_noise_config_for(
            SimpleNamespace(organization_id=7, workflow_configurations=None)
        )
        is None
    )
