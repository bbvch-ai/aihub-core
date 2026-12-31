"""Checks how the nightly failure report finds a culprit PR, since a wrong one assigns an issue to an innocent author.

Run with `uv run --no-project --with pydantic --with pytest pytest .github/scripts/tests`.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from nightly_failure_report import (  # noqa: E402
    FailedTest,
    ModuleReport,
    NightlyFailureReport,
    NightlyRun,
    Suspect,
    Window,
)

MODULE = "packages/core"
TEST_FILE = "packages/core/swiss_ai_hub/core/infrastructure/litellm/tests/integration/test_text_generation_models.py"
CLASSNAME = "swiss_ai_hub.core.infrastructure.litellm.tests.integration.test_text_generation_models"


def nightly(run_id: int, conclusion: str) -> NightlyRun:
    return NightlyRun(
        id=run_id, sha=f"{run_id:040d}", date="2026-12-01", url=f"https://x/{run_id}", conclusion=conclusion
    )


def failed_test(name: str = "test_responds[text-generation/DeepSeek-V4.1-Flash]", module: str = MODULE) -> FailedTest:
    return FailedTest(module=module, classname=CLASSNAME, name=name, file=TEST_FILE, message="HTTP 500")


def suspect(pr: int, files: list[str] | None = None, lines: list[str] | None = None, author: str = "dev") -> Suspect:
    return Suspect(
        sha=f"{pr:040d}", pr=pr, title=f"change {pr}", author=author, is_bot=False, files=files or [],
        changed_lines=lines or [],
    )  # fmt: skip


def report(failed: set[str] = frozenset(), skipped: set[str] = frozenset(), tests: set[str] = frozenset()) -> dict:
    return {
        MODULE: ModuleReport(tests=set(tests) | set(failed) | set(skipped), failed=set(failed), skipped=set(skipped))
    }


def test_the_window_runs_from_the_first_failing_nightly_back_to_the_last_green_one() -> None:
    test = failed_test()
    history = [nightly(3, "failure"), nightly(2, "failure"), nightly(1, "success")]
    reports = {3: report(failed={test.key}), 2: report(failed={test.key})}

    window = NightlyFailureReport.window(test, nightly(4, "failure"), history, lambda run: reports[run.id])

    assert window.first_failing.id == 2
    assert window.last_green is not None and window.last_green.id == 1


def test_a_skipped_or_unreported_test_does_not_end_the_window() -> None:
    test = failed_test()
    history = [nightly(3, "failure"), nightly(2, "failure"), nightly(1, "failure")]
    reports = {3: report(skipped={test.key}), 2: {}, 1: report(tests={test.key})}

    window = NightlyFailureReport.window(test, nightly(4, "failure"), history, lambda run: reports[run.id])

    assert window.first_failing.id == 4
    assert window.last_green is not None and window.last_green.id == 1


def test_green_runs_are_not_downloaded() -> None:
    downloaded: list[int] = []

    def reports_of(run: NightlyRun) -> dict:
        downloaded.append(run.id)
        return {}

    NightlyFailureReport.window(failed_test(), nightly(3, "failure"), [nightly(2, "success")], reports_of)

    assert downloaded == []


def test_only_parameter_values_with_a_digit_name_the_test() -> None:
    assert NightlyFailureReport.name_tokens(failed_test("test_responds[normal]")) == {
        "test_responds",
        "test_text_generation_models",
    }
    assert {"text-generation/DeepSeek-V4.1-Flash", "DeepSeek-V4.1-Flash"} <= NightlyFailureReport.name_tokens(
        failed_test()
    )


def test_a_name_matches_only_as_a_whole_word() -> None:
    test = failed_test()

    named = suspect(1, lines=["  model_name: text-generation/DeepSeek-V4.1-Flash"])
    longer = suspect(2, lines=["  model_name: DeepSeek-V4.1-Flash-Pro"])

    assert NightlyFailureReport.match_reasons(test, named)
    assert NightlyFailureReport.match_reasons(test, longer) == []


def test_a_change_in_the_test_code_folder_matches() -> None:
    folder_change = suspect(1, files=["packages/core/swiss_ai_hub/core/infrastructure/litellm/client.py"])

    assert NightlyFailureReport.match_reasons(failed_test(), folder_change) == [
        "folder:packages/core/swiss_ai_hub/core/infrastructure/litellm/"
    ]


def test_the_culprit_gets_an_assigned_issue_and_the_rest_share_one_unassigned_issue() -> None:
    culprit = suspect(2632, lines=["model_name: text-generation/DeepSeek-V4.1-Flash"], author="nhatduybbv")
    bystander = suspect(2625, files=["packages/web/page.vue"])
    matched, unmatched = failed_test(), failed_test("test_other_thing")
    window = Window(first_failing=nightly(2, "failure"), last_green=nightly(1, "success"))

    drafts = NightlyFailureReport.attribution_drafts(
        [matched, unmatched],
        {matched.key: window, unmatched.key: window},
        {window.key: [culprit, bystander]},
        footer=[],
    )

    assert [(draft.title, draft.assignee) for draft in drafts] == [
        ("Nightly external tests failing since #2632", "nhatduybbv"),
        ("Nightly external tests failing since 2026-12-01, no culprit found", None),
    ]
    assert "**Other PRs in that window (no match):** #2625" in drafts[0].body


def test_many_failures_across_modules_assign_nobody() -> None:
    culprit = suspect(2632, files=[TEST_FILE])
    failures = [failed_test(f"test_case_{index}", MODULE if index % 2 else "packages/agent") for index in range(10)]
    window = Window(first_failing=nightly(2, "failure"), last_green=nightly(1, "success"))

    drafts = NightlyFailureReport.attribution_drafts(
        failures, {test.key: window for test in failures}, {window.key: [culprit]}, footer=[]
    )

    assert len(drafts) == 1
    assert drafts[0].assignee is None
    assert "outage suspected" in drafts[0].title


def test_a_failed_run_without_failing_tests_still_gets_an_issue(tmp_path: Path) -> None:
    drafts = NightlyFailureReport.drafts("owner/repo", nightly(2, "failure"), tmp_path, [MODULE])

    assert [draft.title for draft in drafts] == ["Nightly external tests failed before their tests ran"]
    assert f"`{MODULE}` uploaded no test report" in drafts[0].body


def test_a_closed_issue_is_reused_when_no_open_one_has_the_marker() -> None:
    issues = [
        {"number": 10, "state": "CLOSED", "body": "<!-- nightly-culprit:#2632 -->"},
        {"number": 11, "state": "OPEN", "body": "<!-- nightly-culprit:#2700 -->"},
    ]

    assert NightlyFailureReport.existing_issue(issues, "<!-- nightly-culprit:#2632 -->") == 10
    assert NightlyFailureReport.existing_issue(issues, "<!-- nightly-culprit:#9999 -->") is None


def test_reports_record_failed_and_skipped_tests(tmp_path: Path) -> None:
    report_dir = tmp_path / "packages-core-pytest-report"
    report_dir.mkdir()
    (report_dir / "pytest.xml").write_text(
        '<testsuites><testsuite name="pytest">'
        f'<testcase classname="{CLASSNAME}" name="test_a"><failure message="HTTP 500&#xA;detail" /></testcase>'
        f'<testcase classname="{CLASSNAME}" name="test_b"><skipped message="no key" /></testcase>'
        f'<testcase classname="{CLASSNAME}" name="test_c" />'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )

    reports, failures = NightlyFailureReport.read_reports(tmp_path, [MODULE])

    assert [(failure.name, failure.message) for failure in failures] == [("test_a", "HTTP 500")]
    assert reports[MODULE].skipped == {f"{MODULE}::{CLASSNAME}::test_b"}
    assert len(reports[MODULE].tests) == 3
