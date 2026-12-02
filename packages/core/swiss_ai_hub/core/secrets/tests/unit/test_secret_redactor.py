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
