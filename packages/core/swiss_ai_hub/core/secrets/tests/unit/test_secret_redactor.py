import json

import pytest

from swiss_ai_hub.core.imap.imap_client_config import ImapClientConfig
from swiss_ai_hub.core.secrets.secret_redactor import SecretRedactor

_LONG = "hunter2-mailbox-password"
_SHORT = "admin"
_MASK = SecretRedactor.REDACTED


def test_a_long_secret_is_redacted_inside_text():
    redactor = SecretRedactor({_LONG})

    assert redactor.redact_text(f"login as a@test with {_LONG} refused") == f"login as a@test with {_MASK} refused"


def test_a_short_secret_is_redacted_only_as_a_whole_value():
    redactor = SecretRedactor({_SHORT})

    assert redactor.redact_text(_SHORT) == _MASK
    assert redactor.redact_text("the administrator refused") == "the administrator refused"


def test_the_longer_of_two_overlapping_secrets_is_redacted_whole():
    redactor = SecretRedactor({"secret-value", "secret-value-and-more"})

    assert redactor.redact_text("got secret-value-and-more") == f"got {_MASK}"


@pytest.mark.parametrize("secret", [r"Corp\Mailbox-2026", "it's \"quoted\"-2026", "Pässwort-2026\t"])
@pytest.mark.parametrize(
    "render",
    [
        lambda secret: f"login failed: {ImapClientConfig(host='imap.test', username='a@test', password=secret)}",
        lambda secret: f"response body {json.dumps({'password': secret})}",
        lambda secret: f"response body {json.dumps({'password': secret}, ensure_ascii=False)}",
        lambda secret: f"login failed with {secret}",
    ],
    ids=["str-of-model", "json", "json-unicode", "plain"],
)
def test_a_secret_is_redacted_however_the_text_escapes_it(secret: str, render):
    text = render(secret)

    redacted = SecretRedactor({secret}).redact_text(text)

    assert _MASK in redacted
    for form in (secret, repr(secret)[1:-1], json.dumps(secret)[1:-1], json.dumps(secret, ensure_ascii=False)[1:-1]):
        assert form not in redacted


def test_a_short_secret_is_redacted_as_a_whole_value_in_its_escaped_forms_too():
    redactor = SecretRedactor({"a\\b"})

    assert redactor.redact_text("a\\\\b") == _MASK
    assert redactor.redact_text("path a\\\\b here") == "path a\\\\b here"


def test_nested_values_are_redacted_and_other_values_kept():
    redactor = SecretRedactor({_LONG, _SHORT})
    value = {"imap": {"host": "imap.test", "password": _LONG, "port": 993}, "keys": [_SHORT, "other"], "on": True}

    assert redactor.redact(value) == {
        "imap": {"host": "imap.test", "password": _MASK, "port": 993},
        "keys": [_MASK, "other"],
        "on": True,
    }


def test_from_config_reads_the_values_at_the_secret_paths_across_repeaters():
    config = {"imap": {"password": _LONG, "client_secret": ""}, "servers": [{"api_key": "key-one-12345"}, {}]}

    redactor = SecretRedactor.from_config(config, {"imap.password", "imap.client_secret", "servers.api_key"})

    assert redactor.reveals(f"{_LONG} and key-one-12345")
    assert redactor.redact_text("") == ""


def test_without_secrets_nothing_changes():
    redactor = SecretRedactor.none()
    value = {"text": "anything", "items": ("a", "b")}

    assert redactor.is_empty
    assert redactor.redact(value) is value
    assert not redactor.reveals("anything")
