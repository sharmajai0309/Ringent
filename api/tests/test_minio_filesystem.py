"""MinIO objects are tenant data: private bucket, access only by presigned URL."""

from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from minio import Minio

from api.services.filesystem.minio import MinioFileSystem


@pytest.fixture
def minio_fs():
    with (
        patch.object(Minio, "bucket_exists", return_value=True),
        patch.object(Minio, "set_bucket_policy") as set_policy,
        patch.object(Minio, "delete_bucket_policy") as delete_policy,
    ):
        fs = MinioFileSystem(
            endpoint="minio:9000", public_endpoint="https://files.example.com"
        )
        fs.set_policy, fs.delete_policy = set_policy, delete_policy
        yield fs


def test_bucket_is_not_opened_to_anonymous_access(minio_fs):
    minio_fs.set_policy.assert_not_called()
    minio_fs.delete_policy.assert_called_once_with("voice-audio")


async def test_download_url_is_signed_for_the_public_host(minio_fs):
    url = urlsplit(
        await minio_fs.aget_signed_url("recordings/1/a/call.wav", expiration=600)
    )
    query = parse_qs(url.query)

    assert (url.scheme, url.netloc) == ("https", "files.example.com")
    assert url.path == "/voice-audio/recordings/1/a/call.wav"
    assert query["X-Amz-Expires"] == ["600"]
    assert query["X-Amz-Signature"]


async def test_inline_download_sets_response_content_type(minio_fs):
    url = await minio_fs.aget_signed_url("transcripts/1.txt", force_inline=True)
    query = parse_qs(urlsplit(url).query)

    assert query["response-content-type"] == ["text/plain"]
    assert query["response-content-disposition"] == ["inline"]


async def test_upload_url_is_signed(minio_fs):
    url = urlsplit(await minio_fs.aget_presigned_put_url("campaigns/1/leads.csv"))

    assert url.netloc == "files.example.com"
    assert parse_qs(url.query)["X-Amz-Signature"]


def test_public_endpoint_with_a_path_is_rejected():
    with pytest.raises(ValueError):
        MinioFileSystem(public_endpoint="https://example.com/files")
