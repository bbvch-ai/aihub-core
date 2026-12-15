"""Open one issue per PR that broke the nightly external tests, assigned to that PR's author.

A nightly run on main tests every PR merged since the night before, so no single PR owns its failure. For each failing
test the script walks back through earlier nightly runs to the first one that failed it; only the PRs merged between
that run and the last green one can have caused it. Among those, a PR is the culprit when it touches the failing test's
code folder or its diff names the test (a parameter value with a digit in it, the test function or the test file).
Failures no PR matches share one unassigned issue, and when many tests fail across modules at once (a provider outage
more likely than a code change) nobody is assigned at all, so nobody is blamed on a guess.
Run with `uv run --no-project --with pydantic python .github/scripts/nightly_failure_report.py`; needs `gh`.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable
from pathlib import Path
from typing import Self

from pydantic import BaseModel

WORKFLOW_FILE = "external-tests.yml"
REPORT_SUFFIX = "-pytest-report"
TRACKING_LABEL = "external-tests"
MESSAGE_LIMIT = 200
HISTORY_LIMIT = 30
MIN_TOKEN_LENGTH = 6
OUTAGE_MIN_TESTS = 10
OUTAGE_MIN_MODULES = 2
PR_NUMBER = re.compile(r"\(#(\d+)\)$")


class NightlyRun(BaseModel):
    id: int
    sha: str
    date: str
    url: str
    conclusion: str | None

    @classmethod
    def from_api(cls, run: dict) -> Self:
        return cls(
            id=run["id"],
            sha=run["head_sha"],
            date=run["created_at"][:10],
            url=run["html_url"],
            conclusion=run["conclusion"],
        )

    @property
    def link(self) -> str:
        return f"{self.date} ([run {self.id}]({self.url})) · main @ `{self.sha[:9]}`"


class FailedTest(BaseModel):
    module: str
    classname: str
    name: str
    file: str | None
    message: str

    @property
    def key(self) -> str:
        return f"{self.module}::{self.classname}::{self.name}"

    @property
    def label(self) -> str:
        return f"{self.classname.rsplit('.', 1)[-1]}::{self.name}"


class ModuleReport(BaseModel):
    tests: set[str] = set()
    failed: set[str] = set()
    skipped: set[str] = set()


class Suspect(BaseModel):
    sha: str
    pr: int | None
    title: str
    author: str | None
    is_bot: bool
    files: list[str]
    changed_lines: list[str]

    @property
    def label(self) -> str:
        return f"#{self.pr}" if self.pr else f"`{self.sha[:9]}`"

    @property
    def author_mention(self) -> str:
        if not self.author:
            return "an unknown author"
        return self.author if self.is_bot else f"@{self.author}"


class Window(BaseModel):
    first_failing: NightlyRun
    last_green: NightlyRun | None

    @property
    def key(self) -> str:
        return f"{self.last_green.id if self.last_green else 'none'}..{self.first_failing.id}"


class Match(BaseModel):
    test: FailedTest
    suspect: Suspect
    reasons: list[str]


class IssueDraft(BaseModel):
    marker: str
    title: str
    body: str
    assignee: str | None


class NightlyFailureReport:
    @staticmethod
    def gh(*args: str) -> str:
        return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout

    @classmethod
    def gh_json(cls, path: str) -> dict | list:
        return json.loads(cls.gh("api", path))

    @staticmethod
    def first_line(text: str) -> str:
        return text.strip().splitlines()[0] if text.strip() else ""

    @staticmethod
    def test_file(module: str, classname: str) -> str | None:
        parts = classname.split(".")
        while parts:
            candidate = Path(module, *parts).with_suffix(".py")
            if candidate.is_file():
                return candidate.as_posix()
            parts.pop()
        return None

    @staticmethod
    def code_folder(test_file: str) -> str:
        return test_file.split("/tests/", 1)[0] + "/" if "/tests/" in test_file else test_file.rsplit("/", 1)[0] + "/"

    @staticmethod
    def module_of(report_dir: Path, modules: list[str]) -> str | None:
        prefix = report_dir.name.removesuffix(REPORT_SUFFIX)
        return next((module for module in modules if module.replace("/", "-") == prefix), None)

    @classmethod
    def failed_test(cls, module: str, case: ElementTree.Element, problem: ElementTree.Element) -> FailedTest:
        classname = case.get("classname", "")
        return FailedTest(
            module=module,
            classname=classname,
            name=case.get("name", ""),
            file=cls.test_file(module, classname),
            message=cls.first_line(problem.get("message") or problem.text or "")[:MESSAGE_LIMIT],
        )

    @classmethod
    def read_reports(cls, reports: Path, modules: list[str]) -> tuple[dict[str, ModuleReport], list[FailedTest]]:
        by_module: dict[str, ModuleReport] = {}
        failures: list[FailedTest] = []
        for report in sorted(reports.glob(f"*{REPORT_SUFFIX}/pytest.xml")):
            module = cls.module_of(report.parent, modules)
            if module is None:
                continue
            module_report = by_module.setdefault(module, ModuleReport())
            for case in ElementTree.parse(report).iter("testcase"):
                key = f"{module}::{case.get('classname', '')}::{case.get('name', '')}"
                module_report.tests.add(key)
                if case.find("skipped") is not None:
                    module_report.skipped.add(key)
                problem = case.find("failure") if case.find("failure") is not None else case.find("error")
                if problem is not None:
                    module_report.failed.add(key)
                    failures.append(cls.failed_test(module, case, problem))
        return by_module, failures

    @classmethod
    def earlier_runs(cls, repo: str, current: NightlyRun) -> list[NightlyRun]:
        runs = cls.gh_json(
            f"repos/{repo}/actions/workflows/{WORKFLOW_FILE}/runs"
            f"?event=schedule&branch=main&status=completed&per_page={HISTORY_LIMIT + 1}"
        )
        earlier = [NightlyRun.from_api(run) for run in runs["workflow_runs"] if run["id"] < current.id]
        return sorted(earlier, key=lambda run: run.id, reverse=True)[:HISTORY_LIMIT]

    @classmethod
    def run_reports(cls, repo: str, run: NightlyRun, modules: list[str]) -> dict[str, ModuleReport]:
        target = Path(tempfile.mkdtemp(prefix=f"nightly-{run.id}-"))
        command = ["gh", "run", "download", str(run.id), "--repo", repo, "--dir", str(target)]
        # Expired or never-uploaded reports are an expected state: the run then counts as unknown, not as a pass.
        downloaded = subprocess.run([*command, "--pattern", f"*{REPORT_SUFFIX}"], capture_output=True)
        return cls.read_reports(target, modules)[0] if downloaded.returncode == 0 else {}

    @staticmethod
    def test_state(test: FailedTest, reports: dict[str, ModuleReport]) -> str:
        report = reports.get(test.module)
        if report is None or test.key in report.skipped:
            return "unknown"
        if test.key in report.failed:
            return "failed"
        # A test missing from a report that exists did not exist yet, so that run is where it was last green.
        return "passed"

    @classmethod
    def window(
        cls,
        test: FailedTest,
        current: NightlyRun,
        history: list[NightlyRun],
        reports_of: Callable[[NightlyRun], dict[str, ModuleReport]],
    ) -> Window:
        first_failing = current
        for run in history:
            if run.conclusion == "success":
                return Window(first_failing=first_failing, last_green=run)
            if run.conclusion != "failure":
                continue
            match cls.test_state(test, reports_of(run)):
                case "failed":
                    first_failing = run
                case "passed":
                    return Window(first_failing=first_failing, last_green=run)
        return Window(first_failing=first_failing, last_green=None)

    @classmethod
    def suspect(cls, repo: str, sha: str) -> Suspect:
        commit = cls.gh_json(f"repos/{repo}/commits/{sha}")
        pulls = cls.gh_json(f"repos/{repo}/commits/{sha}/pulls")
        title = cls.first_line(commit["commit"]["message"])
        number = PR_NUMBER.search(title)
        user = pulls[0]["user"] if pulls else commit.get("author") or {}
        changed_lines = [
            line[1:]
            for changed in commit.get("files", [])
            for line in (changed.get("patch") or "").splitlines()
            if line[:1] in "+-" and not line.startswith(("+++", "---"))
        ]
        return Suspect(
            sha=sha,
            pr=pulls[0]["number"] if pulls else int(number.group(1)) if number else None,
            title=PR_NUMBER.sub("", title).strip(),
            author=user.get("login"),
            is_bot=user.get("type") == "Bot",
            files=[changed["filename"] for changed in commit.get("files", [])],
            changed_lines=changed_lines,
        )

    @classmethod
    def suspects(cls, repo: str, window: Window) -> list[Suspect]:
        if window.last_green is None:
            return []
        compare = cls.gh_json(f"repos/{repo}/compare/{window.last_green.sha}...{window.first_failing.sha}")
        return [cls.suspect(repo, commit["sha"]) for commit in compare["commits"]]

    @staticmethod
    def name_tokens(test: FailedTest) -> set[str]:
        function, _, params = test.name.partition("[")
        tokens = {function}
        if test.file:
            tokens.add(Path(test.file).stem)
        if params:
            params = params.removesuffix("]")
            # Only identifiers with a digit (model names, versions) name the test; `normal` or `NOTSET` would match
            # unrelated diffs.
            tokens |= {param for param in (params, params.rsplit("/", 1)[-1]) if any(c.isdigit() for c in param)}
        return {token for token in tokens if len(token) >= MIN_TOKEN_LENGTH}

    @staticmethod
    def names(token: str, line: str) -> bool:
        return re.search(rf"(?<![\w.-]){re.escape(token)}(?![\w.-])", line) is not None

    @classmethod
    def match_reasons(cls, test: FailedTest, suspect: Suspect) -> list[str]:
        reasons = []
        if test.file:
            folder = cls.code_folder(test.file)
            if any(file == test.file or file.startswith(folder) for file in suspect.files):
                reasons.append(f"folder:{folder}")
        named = [
            token for token in cls.name_tokens(test) if any(cls.names(token, line) for line in suspect.changed_lines)
        ]
        return reasons + [f"name:{token}" for token in named]

    @staticmethod
    def why(reasons: set[str]) -> str:
        folders = sorted(reason.removeprefix("folder:") for reason in reasons if reason.startswith("folder:"))
        names = sorted(reason.removeprefix("name:") for reason in reasons if reason.startswith("name:"))
        parts = [f"it changes `{folder}`, the failing test's code" for folder in folders]
        if names:
            parts.append("its diff names " + ", ".join(f"`{name}`" for name in names) + " from the failing tests")
        return " and ".join(parts) + "."

    @staticmethod
    def cell(text: str) -> str:
        return text.replace("|", "\\|").replace("\n", " ")

    @classmethod
    def tests_table(cls, tests: list[FailedTest]) -> list[str]:
        lines = [f"### Failing tests ({len(tests)})", "", "| Module | Test | Reason |", "|---|---|---|"]
        lines += [f"| `{test.module}` | `{cls.cell(test.label)}` | {cls.cell(test.message)} |" for test in tests]
        return lines

    @staticmethod
    def window_lines(window: Window) -> list[str]:
        green = window.last_green.link if window.last_green else f"none in the last {HISTORY_LIMIT} nightly runs"
        return [f"**First failing nightly:** {window.first_failing.link}", f"**Last green nightly:** {green}"]

    @staticmethod
    def labels(suspects: list[Suspect]) -> str:
        return ", ".join(suspect.label for suspect in suspects) or "none"

    @staticmethod
    def latest_run_lines(current: NightlyRun, statuses: dict[str, str]) -> list[str]:
        modules = ", ".join(f"`{module}` {status}" for module, status in statuses.items())
        return [
            "### Latest run",
            "",
            f"{current.link} · {modules}",
            "",
            "Re-run on main: Actions → External Provider Tests → Run workflow.",
        ]

    @staticmethod
    def draft(marker: str, title: str, lines: list[str], assignee: str | None = None) -> IssueDraft:
        body = "\n".join([f"<!-- {marker} -->", f"## {title}", "", *lines]) + "\n"
        return IssueDraft(marker=f"<!-- {marker} -->", title=title, body=body, assignee=assignee)

    @classmethod
    def culprit_draft(
        cls, matches: list[Match], window: Window, others: list[Suspect], footer: list[str]
    ) -> IssueDraft:
        culprit = matches[0].suspect
        reasons = {reason for match in matches for reason in match.reasons}
        lines = [
            f"{culprit.label} {culprit.title}, by {culprit.author_mention}",
            "",
            f"**Why {culprit.label}:** {cls.why(reasons)}",
            *cls.window_lines(window),
            f"**Other PRs in that window (no match):** {cls.labels(others)}",
            "",
            *cls.tests_table([match.test for match in matches]),
            "",
            *footer,
        ]
        assignee = culprit.author if culprit.author and not culprit.is_bot else None
        title = f"Nightly external tests failing since {culprit.label}"
        return cls.draft(f"nightly-culprit:{culprit.label}", title, lines, assignee)

    @classmethod
    def unmatched_draft(
        cls, tests: list[FailedTest], window: Window, suspects: list[Suspect], footer: list[str]
    ) -> IssueDraft:
        if window.last_green is None:
            why = "No green nightly run is old enough to compare with, so no PR could be checked."
        else:
            why = (
                "No PR merged between the last green and the first failing nightly changes these tests' code or "
                "names them. The cause may be the provider or the model rather than a code change."
            )
        lines = [
            why,
            "",
            *cls.window_lines(window),
            f"**PRs in that window:** {cls.labels(suspects)}",
            "",
            *cls.tests_table(tests),
            "",
            *footer,
        ]
        title = f"Nightly external tests failing since {window.first_failing.date}, no culprit found"
        return cls.draft(f"nightly-unmatched:{window.key}", title, lines)

    @classmethod
    def outage_draft(cls, failures: list[FailedTest], matches: list[Match], footer: list[str]) -> IssueDraft:
        modules = sorted({test.module for test in failures})
        matched = sorted({match.suspect.label for match in matches})
        lines = [
            f"{len(failures)} tests failed across {len(modules)} modules in one night, which points to the provider "
            "rather than one PR, so nobody is assigned.",
            "",
            f"**PRs that change these tests' code or name them (not assigned):** {', '.join(matched) or 'none'}",
            "",
            *cls.tests_table(failures),
            "",
            *footer,
        ]
        title = f"Nightly external tests: {len(failures)} failing across {len(modules)} modules (outage suspected)"
        return cls.draft("nightly-outage", title, lines)

    @classmethod
    def setup_draft(cls, statuses: dict[str, str], footer: list[str]) -> IssueDraft:
        missing = [module for module, status in statuses.items() if status == "no test report"]
        if missing:
            cause = (
                ", ".join(f"`{module}`" for module in missing)
                + " uploaded no test report, so "
                + ("its job" if len(missing) == 1 else "their jobs")
                + " failed before the tests ran (setup, service health or a timeout)."
            )
        else:
            cause = "every module uploaded a test report without a failing test; see the run's logs for the cause."
        lines = [f"The run failed but no test failed: {cause}", "", *footer]
        return cls.draft("nightly-setup", "Nightly external tests failed before their tests ran", lines)

    @staticmethod
    def module_statuses(modules: list[str], reports: dict[str, ModuleReport]) -> dict[str, str]:
        statuses = {}
        for module in modules:
            if module not in reports:
                statuses[module] = "no test report"
            else:
                statuses[module] = "failed" if reports[module].failed else "passed"
        return statuses

    @staticmethod
    def is_outage(failures: list[FailedTest]) -> bool:
        modules = {test.module for test in failures}
        return len(failures) >= OUTAGE_MIN_TESTS and len(modules) >= OUTAGE_MIN_MODULES

    @classmethod
    def attribution_drafts(
        cls,
        failures: list[FailedTest],
        windows: dict[str, Window],
        suspects: dict[str, list[Suspect]],
        footer: list[str],
    ) -> list[IssueDraft]:
        matches: list[Match] = []
        unmatched: dict[str, list[FailedTest]] = {}
        for test in failures:
            window_key = windows[test.key].key
            found = [
                Match(test=test, suspect=s, reasons=r)
                for s in suspects[window_key]
                if (r := cls.match_reasons(test, s))
            ]
            matches += found
            if not found:
                unmatched.setdefault(window_key, []).append(test)
        if cls.is_outage(failures):
            return [cls.outage_draft(failures, matches, footer)]
        culprit_shas = {match.suspect.sha for match in matches}
        drafts = []
        for sha in dict.fromkeys(match.suspect.sha for match in matches):
            own = [match for match in matches if match.suspect.sha == sha]
            window = windows[own[0].test.key]
            others = [other for other in suspects[window.key] if other.sha not in culprit_shas]
            drafts.append(cls.culprit_draft(own, window, others, footer))
        for window_key, tests in unmatched.items():
            drafts.append(cls.unmatched_draft(tests, windows[tests[0].key], suspects[window_key], footer))
        return drafts

    @classmethod
    def drafts(cls, repo: str, current: NightlyRun, reports: Path, modules: list[str]) -> list[IssueDraft]:
        current_reports, failures = cls.read_reports(reports, modules)
        statuses = cls.module_statuses(modules, current_reports)
        footer = cls.latest_run_lines(current, statuses)
        if not failures:
            return [cls.setup_draft(statuses, footer)]
        history = cls.earlier_runs(repo, current)
        downloaded: dict[int, dict[str, ModuleReport]] = {}

        def reports_of(run: NightlyRun) -> dict[str, ModuleReport]:
            if run.id not in downloaded:
                downloaded[run.id] = cls.run_reports(repo, run, modules)
            return downloaded[run.id]

        windows = {test.key: cls.window(test, current, history, reports_of) for test in failures}
        suspects = {window.key: [] for window in windows.values()}
        for window in {window.key: window for window in windows.values()}.values():
            suspects[window.key] = cls.suspects(repo, window)
        return cls.attribution_drafts(failures, windows, suspects, footer)

    @classmethod
    def issues_with_markers(cls, repo: str) -> list[dict]:
        listed = cls.gh(
            "issue", "list", "--repo", repo, "--label", TRACKING_LABEL, "--state", "all", "--limit", "500",
            "--json", "number,state,body",
        )  # fmt: skip
        return json.loads(listed)

    @classmethod
    def existing_issue(cls, issues: list[dict], marker: str) -> int | None:
        with_marker = [issue for issue in issues if marker in (issue["body"] or "")]
        open_first = sorted(with_marker, key=lambda issue: (issue["state"] != "OPEN", -issue["number"]))
        return open_first[0]["number"] if open_first else None

    @classmethod
    def create(cls, repo: str, draft: IssueDraft) -> None:
        create = ["issue", "create", "--repo", repo, "--label", TRACKING_LABEL, "--title", draft.title]
        create += ["--body", draft.body]
        if draft.assignee is None:
            cls.gh(*create)
            return
        assigned = subprocess.run(["gh", *create, "--assignee", draft.assignee], capture_output=True, text=True)
        if assigned.returncode != 0:
            # Someone outside the repository cannot be assigned; the body still names them.
            print(f"Could not assign {draft.assignee}, creating unassigned: {assigned.stderr.strip()}", file=sys.stderr)
            cls.gh(*create)

    @classmethod
    def post(cls, repo: str, drafts: list[IssueDraft]) -> None:
        cls.gh(
            "label", "create", TRACKING_LABEL, "--repo", repo, "--force",
            "--description", "Nightly third-party provider tests", "--color", "D93F0B",
        )  # fmt: skip
        issues = cls.issues_with_markers(repo)
        for draft in drafts:
            existing = cls.existing_issue(issues, draft.marker)
            # A closed issue gets the comment too: closing a wrong attribution must not reopen or reassign it.
            if existing:
                cls.gh("issue", "comment", str(existing), "--repo", repo, "--body", draft.body)
            else:
                cls.create(repo, draft)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--run-id", type=int, required=True, help="The failed nightly run")
    parser.add_argument(
        "--reports", type=Path, required=True, help="Folder holding that run's *-pytest-report artifacts"
    )
    parser.add_argument("--test-matrix", required=True, help="The run's test matrix JSON from ci_targets.py")
    parser.add_argument("--output-dir", type=Path, required=True, help="Each issue is also written here as markdown")
    parser.add_argument("--post", action="store_true", help="Create or comment on the issues; without it, only write")
    args = parser.parse_args()

    modules = [entry["module"] for entry in json.loads(args.test_matrix)]
    current = NightlyRun.from_api(NightlyFailureReport.gh_json(f"repos/{args.repo}/actions/runs/{args.run_id}"))
    drafts = NightlyFailureReport.drafts(args.repo, current, args.reports, modules)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for index, draft in enumerate(drafts, start=1):
        (args.output_dir / f"{index:02d}.md").write_text(
            f"title: {draft.title}\nassignee: {draft.assignee or '-'}\n\n{draft.body}", encoding="utf-8"
        )
        print(f"{draft.title} -> {draft.assignee or 'unassigned'}")
    if args.post:
        NightlyFailureReport.post(args.repo, drafts)


if __name__ == "__main__":
    main()
