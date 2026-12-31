import io
import logging
from collections.abc import Generator
from enum import StrEnum

import pytest
from uvicorn.logging import AccessFormatter

from swiss_ai_hub.core.infrastructure.logging import logger as logger_module
from swiss_ai_hub.core.infrastructure.logging.redacting_log_record_factory import RedactingLogRecordFactory
from swiss_ai_hub.core.secrets.telemetry_redactor import TelemetryRedactor

pytestmark = pytest.mark.unit

_SECRET = "sk-Zx81-made-up_token-value-for-tests"


class _AccessLogAtoms(dict):
    """Like gunicorn's: a key it lacks reads as `-`."""

    def __missing__(self, key: str) -> str:
        return "-"


class _Color(StrEnum):
    RED = "red"


@pytest.fixture
def output() -> io.StringIO:
    return io.StringIO()


@pytest.fixture
def handler(output: io.StringIO) -> logging.StreamHandler:
    return logging.StreamHandler(output)


@pytest.fixture
def logger(handler: logging.StreamHandler) -> Generator[logging.Logger]:
    original_factory = logging.getLogRecordFactory()
    RedactingLogRecordFactory.install(TelemetryRedactor(set()))
    logger = logging.Logger("test_redacting_log_record_factory")
    logger.addHandler(handler)
    yield logger
    logging.setLogRecordFactory(original_factory)


@pytest.mark.parametrize(
    ("message", "args", "expected"),
    [
        ("got %s", (_SECRET,), "got ••••••••"),
        ("password=%s", ("hunter2",), "password=••••••••"),
        ("headers %s", ({"Authorization": "Bearer hunter2"},), "headers {'Authorization': '••••••••'}"),
        ("%(user)s uses %(api_key)s", ({"user": "a", "api_key": "hunter2"},), "a uses ••••••••"),
        ("failed: %s", (ValueError(f"bad {_SECRET}"),), "failed: bad ••••••••"),
        ("%d of %d done", (1, 2), "1 of 2 done"),
        ("100% of nothing", (), "100% of nothing"),
        ("color %r", (_Color.RED,), "color <_Color.RED: 'red'>"),
        ("shape %s", ((1, "a"),), "shape (1, 'a')"),
        ("%(status)s %(missing)s", (_AccessLogAtoms(status="200"),), "200 -"),
        ("%(token)s %(missing)s", (_AccessLogAtoms(token="hunter2"),), "•••••••• -"),
    ],
)
def test_a_logged_credential_is_masked(
    logger: logging.Logger, output: io.StringIO, message: str, args: tuple, expected: str
) -> None:
    logger.info(message, *args)

    assert output.getvalue() == f"{expected}\n"


def test_a_credential_in_a_traceback_is_masked(logger: logging.Logger, output: io.StringIO) -> None:
    try:
        raise RuntimeError(f"rejected {_SECRET}")
    except RuntimeError:
        logger.exception("call failed")

    assert _SECRET not in output.getvalue()
    assert "RuntimeError: rejected ••••••••" in output.getvalue()


def test_the_access_log_still_reads_its_arguments_by_position(
    logger: logging.Logger, handler: logging.StreamHandler, output: io.StringIO
) -> None:
    handler.setFormatter(AccessFormatter("%(client_addr)s %(request_line)s %(status_code)s", use_colors=False))

    logger.info('%s - "%s %s HTTP/%s" %d', "10.0.0.1:5", "GET", "/files?token=hunter2", "1.1", 200)

    assert output.getvalue() == "10.0.0.1:5 GET /files?token=•••••••• HTTP/1.1 200 OK\n"


def test_a_malformed_exception_neither_raises_nor_leaks(logger: logging.Logger, output: io.StringIO) -> None:
    logger.error(f"rejected {_SECRET}", exc_info=("a", "b", "c"))

    assert _SECRET not in output.getvalue()
    assert "withheld" in output.getvalue()


@pytest.mark.parametrize("argument", [ValueError("api_key=hunter2"), {"count": ValueError("api_key=hunter2")}])
def test_a_message_that_does_not_fit_its_arguments_is_masked(
    logger: logging.Logger, capsys: pytest.CaptureFixture[str], argument: object
) -> None:
    logger.info("password=hunter2 %(count)d" if isinstance(argument, dict) else "password=hunter2 %d", argument)

    reported = capsys.readouterr().err
    assert "Message: 'password=••••••••" in reported
    assert "hunter2" not in reported.partition("Message: ")[2]


def test_enabling_logging_once_or_twice_installs_the_masking_once(monkeypatch: pytest.MonkeyPatch) -> None:
    root_logger = logging.getLogger()
    original_factory, original_level = logging.getLogRecordFactory(), root_logger.level
    monkeypatch.setattr(logger_module, "_logging_configured", False)
    monkeypatch.setattr(root_logger, "handlers", [])
    try:
        logger_module.enable_logging(logging.INFO)
        installed_factory = logging.getLogRecordFactory()
        logger_module.enable_logging(logging.INFO)

        assert isinstance(installed_factory, RedactingLogRecordFactory)
        assert logging.getLogRecordFactory() is installed_factory
    finally:
        logging.setLogRecordFactory(original_factory)
        root_logger.setLevel(original_level)
