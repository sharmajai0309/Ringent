from api.utils.api_key import generate_api_key, hash_api_key


def test_generated_key_uses_ringent_prefix_and_matches_hash():
    raw, key_hash, prefix = generate_api_key()
    assert raw.startswith("rs_")
    assert prefix == raw[:8]
    assert key_hash == hash_api_key(raw)
