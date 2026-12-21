"""The My Files upload limit: set in whole MB by operators, read from the environment, and the same number in code and
in the env files, because k8s runs on the code default while compose runs on `.env.prod`."""

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from swiss_ai_hub.api.request_limits.api_request_limit_settings import ApiRequestLimitSettings

VARIABLE = "API_REQUEST_MY_FILES_MAX_UPLOAD_MB"
REPO_ROOT = Path(__file__).parents[6]


def test_my_files_uploads_default_to_50_mb_of_1048576_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(VARIABLE, raising=False)

    limits = ApiRequestLimitSettings()

    assert limits.MY_FILES_MAX_UPLOAD_MB == 50
    assert limits.my_files_max_upload_bytes == 52_428_800


def test_the_my_files_limit_is_read_from_the_environment_in_mb(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VARIABLE, "1")

    assert ApiRequestLimitSettings().my_files_max_upload_bytes == 1_048_576


@pytest.mark.parametrize("value", ["0", "-1", "1.5", "abc"])
def test_a_my_files_limit_that_is_not_a_positive_whole_number_is_refused(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(VARIABLE, value)

    with pytest.raises(ValidationError):
        ApiRequestLimitSettings()


@pytest.mark.parametrize("env_file", [".env.prod", ".env.dev"])
def test_the_env_files_carry_the_code_default(env_file: str) -> None:
    text = (REPO_ROOT / env_file).read_text()

    values = re.findall(rf"^{VARIABLE}='(\d+)'$", text, flags=re.MULTILINE)

    assert values == [str(ApiRequestLimitSettings.model_fields["MY_FILES_MAX_UPLOAD_MB"].default)]
