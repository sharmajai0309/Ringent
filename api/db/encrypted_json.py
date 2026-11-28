"""JSON columns whose secrets are encrypted before they reach the database.

The column type does the work, so every ORM read and write goes through it and no
caller can forget. Two shapes:

``EncryptedJSON``: the whole value, for columns that hold only credentials.

    {"__enc__": 2, "kid": "<key id>", "ct": "<base64>",
     "idx": {"field": "<keyed hash>"}, <plain fields>}

``SecretFieldsJSON``: named fields only, for flows and settings where everything else
must stay readable JSON. Each secret becomes the string ``enc:v2:<key id>:<base64>``.

Encryption is authenticated (NaCl SecretBox), so a changed or wrongly keyed value raises
instead of returning garbage. A secret that SQL must find, such as the account id inbound
calls route on, gets a keyed hash in ``idx``. A field that is not secret and that SQL
reads, such as a lease status, stays beside it as it is.

Keys. Writes use ``DATA_ENCRYPTION_KEY``. Reads also accept
``DATA_ENCRYPTION_KEYS_PREVIOUS`` and, for rows written before a dedicated key was set,
``OSS_JWT_SECRET``. Only a local OSS run with no key still writes with that fallback; every
other deployment refuses to start. ``scripts/encrypt_credentials.py`` moves everything to the
current key. A value with no marker is from before encryption and is read as it is until
``ALLOW_PLAINTEXT_CREDENTIAL_READS`` is switched off.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import re
from collections.abc import Callable
from typing import Any

import nacl.exceptions
import nacl.secret
from loguru import logger
from sqlalchemy import JSON, String, or_, type_coerce
from sqlalchemy.types import TypeDecorator

from api import constants

MARKER = "__enc__"
VERSION = 2
_ENVELOPE_VERSIONS = (1, 2)
FIELD_PREFIX = "enc:v2:"
_warned_about_fallback = False


class CredentialDecryptionError(Exception):
    """A stored secret cannot be read. Never carries the value."""


def key_id(material: str) -> str:
    """Names a key in stored data. Reveals nothing about it."""
    return hashlib.sha256(f"ringent-key-id:{material}".encode()).hexdigest()[:12]


def _write_material() -> str:
    global _warned_about_fallback
    if constants.DATA_ENCRYPTION_KEY:
        return constants.DATA_ENCRYPTION_KEY
    if not _warned_about_fallback:
        _warned_about_fallback = True
        logger.warning(
            "DATA_ENCRYPTION_KEY is not set: this local run encrypts with OSS_JWT_SECRET. "
            "Set a dedicated key and run scripts/encrypt_credentials.py."
        )
    return constants.OSS_JWT_SECRET


def _read_materials() -> list[str]:
    """Every key that may open stored data, the current one first."""
    materials = [
        constants.DATA_ENCRYPTION_KEY,
        *constants.DATA_ENCRYPTION_KEYS_PREVIOUS,
        constants.OSS_JWT_SECRET,
    ]
    return list(dict.fromkeys(m for m in materials if m))


def current_key_id() -> str:
    return key_id(_write_material())


def has_dedicated_key() -> bool:
    return bool(constants.DATA_ENCRYPTION_KEY)


def _box(material: str) -> nacl.secret.SecretBox:
    key = hashlib.sha256(f"ringent-credentials:v1:{material}".encode()).digest()
    return nacl.secret.SecretBox(key)


def _seal(plain: bytes) -> str:
    return base64.b64encode(_box(_write_material()).encrypt(plain)).decode()


def _open(ciphertext: str, kid: str | None) -> bytes:
    """Open with the key named by ``kid``, or try each known key if it names none."""
    materials = _read_materials()
    if kid is not None:
        materials = [m for m in materials if key_id(m) == kid]
    raw = base64.b64decode(ciphertext)
    for material in materials:
        try:
            return _box(material).decrypt(raw)
        except nacl.exceptions.CryptoError:
            continue
    raise nacl.exceptions.CryptoError


def _index_with(material: str, value: Any) -> str:
    key = hashlib.sha256(f"ringent-credentials-index:v1:{material}".encode()).digest()
    return hmac.new(key, str(value).encode(), hashlib.sha256).hexdigest()


def blind_index(value: Any) -> str:
    """A keyed hash: SQL can match it, and without the key it reveals nothing."""
    return _index_with(_write_material(), value)


def _unreadable() -> CredentialDecryptionError:
    return CredentialDecryptionError(
        "A stored credential could not be decrypted: its key is not available "
        "or the value was changed."
    )


def _refuse_plaintext() -> None:
    if not constants.ALLOW_PLAINTEXT_CREDENTIAL_READS:
        raise CredentialDecryptionError(
            "An unencrypted credential was found and plaintext reads are off. "
            "Run scripts/encrypt_credentials.py."
        )


class _Stored(dict):
    """Marks a value as already encrypted. Anything else a caller passes gets encrypted,
    so a request cannot plant its own envelope."""


def is_encrypted(stored: Any) -> bool:
    return isinstance(stored, dict) and stored.get(MARKER) in _ENVELOPE_VERSIONS


def encrypt_value(
    value: Any,
    *,
    index_fields: tuple[str, ...] = (),
    plain_fields: tuple[str, ...] = (),
) -> dict:
    """The stored form of ``value``."""
    if isinstance(value, _Stored):
        return value
    stored = _Stored()
    if isinstance(value, dict):
        stored.update({f: value[f] for f in plain_fields if f in value})
        index = {
            f: blind_index(value[f])
            for f in index_fields
            if value.get(f) not in (None, "")
        }
        if index:
            stored["idx"] = index
    stored["ct"] = _seal(json.dumps(value, separators=(",", ":")).encode())
    stored["kid"] = current_key_id()
    stored[MARKER] = VERSION
    return stored


def decrypt_value(stored: Any) -> Any:
    if not is_encrypted(stored):
        _refuse_plaintext()
        return stored
    try:
        return json.loads(_open(stored["ct"], stored.get("kid")))
    except (nacl.exceptions.CryptoError, KeyError, TypeError, ValueError):
        # `from None`: the original error must not travel with the stored bytes.
        raise _unreadable() from None


def encrypt_field(value: Any) -> str:
    plain = json.dumps(value, separators=(",", ":")).encode()
    return f"{FIELD_PREFIX}{current_key_id()}:{_seal(plain)}"


def is_encrypted_field(stored: Any) -> bool:
    return isinstance(stored, str) and stored.startswith(FIELD_PREFIX)


def decrypt_field(stored: Any) -> Any:
    if not is_encrypted_field(stored):
        _refuse_plaintext()
        return stored
    try:
        kid, ciphertext = stored[len(FIELD_PREFIX) :].split(":", 1)
        return json.loads(_open(ciphertext, kid))
    except (nacl.exceptions.CryptoError, TypeError, ValueError):
        raise _unreadable() from None


def _field_is_current(stored: Any) -> bool:
    return is_encrypted_field(stored) and stored.startswith(
        f"{FIELD_PREFIX}{current_key_id()}:"
    )


class EncryptedJSON(TypeDecorator):
    impl = JSON
    cache_ok = True

    def __init__(
        self,
        *,
        index_fields: tuple[str, ...] = (),
        plain_fields: tuple[str, ...] = (),
    ) -> None:
        super().__init__()
        self.index_fields = index_fields
        self.plain_fields = plain_fields

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return encrypt_value(
            value, index_fields=self.index_fields, plain_fields=self.plain_fields
        )

    def process_result_value(self, value, dialect):
        return None if value is None else decrypt_value(value)

    def coerce_compared_value(self, op, value):
        # A key or a value compared in SQL is not a column value, so it is not encrypted.
        return String() if isinstance(value, str) else JSON()

    def is_current(self, stored: Any) -> bool:
        return is_encrypted(stored) and stored.get("kid") == current_key_id()

    def is_plain(self, stored: Any) -> bool:
        return not is_encrypted(stored)

    def reencrypted(self, stored: Any) -> Any:
        """The stored form under the current key. Raises if the old value cannot be read."""
        plain = stored if not is_encrypted(stored) else decrypt_value(stored)
        new = encrypt_value(
            plain, index_fields=self.index_fields, plain_fields=self.plain_fields
        )
        if decrypt_value(new) != plain:
            raise ValueError("value did not survive encryption")
        return dict(new)

    def stored_secrets(self, stored: Any) -> list[Any]:
        return [stored]


# The header names a person uses for a secret. Others stay readable, as they configure
# behaviour rather than grant access; a secret belongs in a credential in any case.
_SECRET_HEADER = re.compile(
    r"authorization|api[-_]?key|token|secret|password|cookie|signature",
    re.IGNORECASE,
)


def is_secret_header(name: Any) -> bool:
    return bool(_SECRET_HEADER.search(str(name or "")))


class SecretFieldsJSON(TypeDecorator):
    """A JSON document with named secret fields. ``walk`` visits exactly those fields and
    nothing else, so the rest of the document keeps its meaning."""

    impl = JSON
    cache_ok = True
    walk: Callable[[dict, Callable[[Any], Any]], None]

    def _mapped(self, value: Any, transform: Callable[[Any], Any]) -> Any:
        if not isinstance(value, dict):
            return value
        result = copy.deepcopy(value)
        type(self).walk(result, transform)
        return result

    def process_bind_param(self, value, dialect):
        return self._mapped(value, encrypt_field)

    def process_result_value(self, value, dialect):
        return self._mapped(value, decrypt_field)

    def coerce_compared_value(self, op, value):
        return String() if isinstance(value, str) else JSON()

    def stored_secrets(self, stored: Any) -> list[Any]:
        found: list[Any] = []

        def collect(leaf: Any) -> Any:
            found.append(leaf)
            return leaf

        self._mapped(stored, collect)
        return found

    def is_current(self, stored: Any) -> bool:
        return all(_field_is_current(leaf) for leaf in self.stored_secrets(stored))

    def is_plain(self, stored: Any) -> bool:
        return any(not is_encrypted_field(s) for s in self.stored_secrets(stored))

    def reencrypted(self, stored: Any) -> Any:
        def move(leaf: Any) -> Any:
            if _field_is_current(leaf):
                return leaf
            plain = decrypt_field(leaf) if is_encrypted_field(leaf) else leaf
            new = encrypt_field(plain)
            if decrypt_field(new) != plain:
                raise ValueError("value did not survive encryption")
            return new

        return self._mapped(stored, move)


def _walk_workflow_definition(definition: dict, transform) -> None:
    from api.services.configuration.masking import _secret_fields_for_node_type

    for node in definition.get("nodes") or []:
        if not isinstance(node, dict) or not isinstance(node.get("data"), dict):
            continue
        data = node["data"]
        for field in _secret_fields_for_node_type(node.get("type")):
            if data.get(field):
                data[field] = transform(data[field])
        if node.get("type") == "webhook":
            for header in data.get("custom_headers") or []:
                if (
                    isinstance(header, dict)
                    and header.get("value")
                    and is_secret_header(header.get("key"))
                ):
                    header["value"] = transform(header["value"])


def _walk_service_secrets(service: Any, transform) -> None:
    """The secret fields of model settings, at any depth of the v2 override only."""
    from api.services.configuration.masking import SERVICE_SECRET_FIELDS

    if isinstance(service, dict):
        for key, nested in service.items():
            if key in SERVICE_SECRET_FIELDS:
                if nested:
                    service[key] = transform(nested)
            else:
                _walk_service_secrets(nested, transform)
    elif isinstance(service, list):
        for item in service:
            _walk_service_secrets(item, transform)


def _walk_workflow_configurations(config: dict, transform) -> None:
    from api.services.configuration.masking import (
        MODEL_OVERRIDE_FIELDS,
        SERVICE_SECRET_FIELDS,
    )

    overrides = config.get("model_overrides")
    if isinstance(overrides, dict):
        for section in MODEL_OVERRIDE_FIELDS:
            service = overrides.get(section)
            if isinstance(service, dict):
                for field in SERVICE_SECRET_FIELDS:
                    if service.get(field):
                        service[field] = transform(service[field])
    _walk_service_secrets(config.get("model_configuration_v2_override"), transform)


class WorkflowDefinitionJSON(SecretFieldsJSON):
    cache_ok = True
    walk = staticmethod(_walk_workflow_definition)


class WorkflowConfigurationsJSON(SecretFieldsJSON):
    cache_ok = True
    walk = staticmethod(_walk_workflow_configurations)


def stored_field_equals(column, field: str, value: str):
    """SQL for "this field of the encrypted column equals value": rows under any known
    key, and rows from before encryption."""
    raw = type_coerce(column, JSON)
    indexes = [_index_with(m, value) for m in _read_materials()]
    return or_(
        raw["idx"][field].as_string().in_(indexes),
        raw[field].as_string() == value,
    )
