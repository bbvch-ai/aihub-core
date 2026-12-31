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
        ("Authorization: ApiKey hunter2", _PASSWORD),
        ("Cookie: theme=dark; session=hunter2", _PASSWORD),
        ('Cookie: theme="dark"; session=hunter2', _PASSWORD),
        ('Authorization: Digest username="bob", response="hunter2"', _PASSWORD),
        ("NATS_TOKEN=hunter2", _PASSWORD),
        ("bad token, api_key=hunter2", _PASSWORD),
        ("password secret=hunter2", _PASSWORD),
        ("user_token_value=hunter2", _PASSWORD),
        ("amqp://bob:pa?hunter2@mq/vhost", _PASSWORD),
        ("MilvusResource(uri='http://milvus', token='root:hunter2')", _PASSWORD),
        ("password=ab(hunter2)", _PASSWORD),
        ("1 validation error\npassword\n  Too short [type=short, input_value='hunter2', input_type=str]", _PASSWORD),
        ("[(b'x-api-key', b'hunter2')]", _PASSWORD),
        ("{'authorization': ['hunter2']}", _PASSWORD),
        ("nats://0123456789abcdef0123@nats:4222", "0123456789abcdef0123"),
        ("GET /blob?sv=1&sig=hunter2 HTTP/1.1", _PASSWORD),
        ("AccountName=a;AccountKey=hunter2;", _PASSWORD),
        ("İ {'password': 'hunter2'}", _PASSWORD),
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
        ("-----BEGIN PRIVATE KEY-----\nMIIcut\noff", "off"),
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
        '{"api_key": 12345, "token": 7}',
        'Bearer authorization_uri="https://login.example/tenant"',
        "http://localhost:3333?mail=joe@example.com",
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


@pytest.mark.parametrize("value", [["Basic dXNlcjpwYXNz"], b"hunter2", {"value": _PASSWORD}])
def test_a_field_with_a_secret_name_is_masked_whatever_holds_the_value(redactor: TelemetryRedactor, value) -> None:
    assert redactor.redact_fields({"http.request.header.authorization": value}) == {
        "http.request.header.authorization": _MASK
    }


def test_a_long_secret_setting_is_masked_whatever_its_shape() -> None:
    redactor = TelemetryRedactor.from_settings(
        {
            "SUPERUSER_TOKEN": "plain words as a token",
            "S3_STORAGE_ACCESS_KEY": "admin",
            "LANGFUSE_PUBLIC_KEY": "public-key-of-the-project",
            "SERVICE_NAME": "a-harmless-service-name",
        }
    )

    text = "plain words as a token | admin | public-key-of-the-project | a-harmless-service-name"

    assert redactor.redact_text(text) == f"{_MASK} | admin | public-key-of-the-project | a-harmless-service-name"


def test_a_quoted_setting_is_masked_as_the_service_uses_it() -> None:
    redactor = TelemetryRedactor.from_settings({"nats_token": "'plain words as a token'\n"})

    assert redactor.redact_text("sent plain words as a token") == f"sent {_MASK}"


def test_a_header_inside_json_is_masked_without_the_fields_after_it(redactor: TelemetryRedactor) -> None:
    text = '{"message": "sent Authorization: Basic hunter2", "attempt": 1}'

    assert redactor.redact_text(text) == f'{{"message": "sent Authorization: {_MASK}", "attempt": 1}}'
