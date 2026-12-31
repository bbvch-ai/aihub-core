import json

import pytest
from pydantic import BaseModel, SecretStr

from swiss_ai_hub.core.secrets.telemetry_redactor import TelemetryRedactor

pytestmark = pytest.mark.unit

_MASK = TelemetryRedactor.MASK
_API_TOKEN = "sk-Zx81-made-up_token-value-for-tests"
_JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ0ZXN0In0.c2lnbmF0dXJl"
_PASSWORD = "hunter2"


class _Login(BaseModel):
    username: str = "a@test"
    password: str = _PASSWORD


@pytest.fixture
def redactor() -> TelemetryRedactor:
    return TelemetryRedactor(set())


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        (f"Unknown token {_API_TOKEN}", _API_TOKEN),
        (f"Authorization: Bearer {_API_TOKEN}", _API_TOKEN),
        ("Authorization: Bearer short", "short"),
        ("Authorization: Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"),
        ("sent bearer 0123456789abcdef0123", "0123456789abcdef0123"),
        (f"decoding {_JWT} failed", "eyJzdWIiOiJ0ZXN0In0"),
        ("stored enc:v1:gAAAAABmYWtl_ciphertext==", "gAAAAABmYWtl_ciphertext"),
        ("mongodb://root:hunter2@mongo:27017/db", _PASSWORD),
        ("grant_type=client_credentials&client_secret=hunter2&scope=x", _PASSWORD),
        ("GET /download?token=hunter2 HTTP/1.1", _PASSWORD),
        (f"login failed for {_Login()}", _PASSWORD),
        (f"config {_Login().model_dump()}", _PASSWORD),
        (json.dumps({"password": 'hunter2 "with" quotes'}), "with"),
        (json.dumps({"body": json.dumps({"clientSecret": 'hunter2 "with" quotes'})}), "with"),
        (json.dumps({"token": _PASSWORD}), _PASSWORD),
        ("{'api_key': 'hunter2-cut-off-befo", _PASSWORD),
        ("[(b'authorization', b'Bearer 0123456789abcdef0123')]", "0123456789abcdef0123"),
        ("-----BEGIN RSA PRIVATE KEY-----\nMIIfake\n-----END RSA PRIVATE KEY-----", "MIIfake"),
    ],
)
def test_a_credential_in_text_is_masked(redactor: TelemetryRedactor, text: str, secret: str) -> None:
    redacted = redactor.redact_text(text)

    assert secret not in redacted
    assert _MASK in redacted
    assert redactor.redact_text(redacted) == redacted


@pytest.mark.parametrize(
    "text",
    [
        "Token authentication failed: Unknown token: no matching row (revoked or never issued)",
        "Invalid token: Signature has expired",
        "Bearer authentication OpenWebuiAuthHandler failed",
        "invalid_token: The access token expired",
        "secret:\n  name: openwebui",
        "usage: prompt_tokens=120 max_tokens=4096 token_count=77",
        "revoked token_id=665f1c2ab4e8f0a1b2c3d4e5 with token_scope=['aihub.user.>']",
        "password=None api_key=null",
        f"password={SecretStr('x')!r}",
        '{"password": "", "port": 993}',
        "task-management-and-risk-assessment-overview",
        "https://hub.example/api/v1/agents?page=2",
    ],
)
def test_text_without_a_credential_is_unchanged(redactor: TelemetryRedactor, text: str) -> None:
    assert redactor.redact_text(text) == text


def test_a_field_with_a_secret_name_is_masked_whole(redactor: TelemetryRedactor) -> None:
    fields = {"input.token_value": _PASSWORD, "input.token_id": "42", "password": "", "nested": [{"apiKey": _PASSWORD}]}

    assert redactor.redact_fields(fields) == {
        "input.token_value": _MASK,
        "input.token_id": "42",
        "password": "",
        "nested": [{"apiKey": _MASK}],
    }


def test_a_long_secret_of_the_environment_is_masked_whatever_its_shape() -> None:
    redactor = TelemetryRedactor.from_environment(
        {
            "SUPERUSER_TOKEN": "plain words as a token",
            "S3_STORAGE_ACCESS_KEY": "admin",
            "LANGFUSE_PUBLIC_KEY": "public-key-of-the-project",
            "SERVICE_NAME": "a-harmless-service-name",
        }
    )

    text = "plain words as a token | admin | public-key-of-the-project | a-harmless-service-name"

    assert redactor.redact_text(text) == f"{_MASK} | admin | public-key-of-the-project | a-harmless-service-name"
