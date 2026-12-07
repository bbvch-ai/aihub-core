"""Open one issue per PR that broke the nightly external tests, assigned to that PR's author.

A nightly run on main tests every PR merged since the night before, so no single PR owns its failure. For each failing
test the script walks back through earlier nightly runs to the first one that failed it; only the PRs merged between
that run and the last green one can have caused it. Among those, a PR is the culprit when it touches the failing test's
code folder or its diff names the test (a parameter value, the test function or the test file). A failing test that no
PR matches gets an unassigned issue instead, so nobody is blamed on a guess.
Run with `uv run --no-project --with pydantic python .github/scripts/nightly_failure_report.py`; needs `gh`.
"""

import argparse
import json
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from typing import Self

from pydantic import BaseModel

WORKFLOW_FILE = "external-tests.yml"
REPORT_SUFFIX = "-pytest-report"
TRACKING_LABEL = "external-tests"
MESSAGE_LIMIT = 200
HISTORY_LIMIT = 30
MIN_TOKEN_LENGTH = 6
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
    tests: set[str]
    failed: set[str]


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
    def read_reports(cls, reports: Path, modules: list[str]) -> tuple[dict[str, ModuleReport], list[FailedTest]]:
        by_module: dict[str, ModuleReport] = {}
        failures: list[FailedTest] = []
        for report in sorted(reports.glob(f"*{REPORT_SUFFIX}/pytest.xml")):
            module = cls.module_of(report.parent, modules)
            if module is None:
                continue
            module_report = by_module.setdefault(module, ModuleReport(tests=set(), failed=set()))
            for case in ElementTree.parse(report).iter("testcase"):
                classname, name = case.get("classname", ""), case.get("name", "")
                key = f"{module}::{classname}::{name}"
                module_report.tests.add(key)
                problem = case.find("failure") if case.find("failure") is not None else case.find("error")
                if problem is None:
                    continue
                module_report.failed.add(key)
                message = cls.first_line(problem.get("message") or problem.text or "")
                failures.append(
                    FailedTest(
                        module=module,
                        classname=classname,
                        name=name,
                        file=cls.test_file(module, classname),
                        message=message[:MESSAGE_LIMIT],
                    )
                )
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
        # Expired or never-uploaded reports are an expected state: the run then counts as unknown, not as a pass.
        downloaded = subprocess.run(
            [
                "gh",
                "run",
                "download",
                str(run.id),
                "--repo",
                repo,
                "--dir",
                str(target),
                "--pattern",
                f"*{REPORT_SUFFIX}",
            ],
            capture_output=True,
        )
        return cls.read_reports(target, modules)[0] if downloaded.returncode == 0 else {}

    @staticmethod
    def test_state(test: FailedTest, run: NightlyRun, reports: dict[str, ModuleReport]) -> str:
        if run.conclusion == "success":
            return "passed"
        if run.conclusion != "failure" or test.module not in reports:
            return "unknown"
        return "failed" if test.key in reports[test.module].failed else "passed"

    @classmethod
    def window(cls, test: FailedTest, current: NightlyRun, history: list[tuple[NightlyRun, dict]]) -> Window:
        first_failing = current
        for run, reports in history:
            match cls.test_state(test, run, reports):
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
            params = params.rstrip("]")
            tokens |= {params, params.rsplit("/", 1)[-1]}
        return {token for token in tokens if len(token) >= MIN_TOKEN_LENGTH}

    @classmethod
    def match_reasons(cls, test: FailedTest, suspect: Suspect) -> list[str]:
        reasons = []
        if test.file:
            folder = cls.code_folder(test.file)
            if any(file == test.file or file.startswith(folder) for file in suspect.files):
                reasons.append(f"folder:{folder}")
        named = [token for token in cls.name_tokens(test) if any(token in line for line in suspect.changed_lines)]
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
    def latest_run_lines(current: NightlyRun, statuses: dict[str, str]) -> list[str]:
        modules = ", ".join(f"`{module}` {status}" for module, status in statuses.items())
        return [
            "### Latest run",
            "",
            f"{current.link} · {modules}",
            "",
            "Re-run on main: Actions → External Provider Tests → Run workflow.",
        ]

    @classmethod
    def culprit_draft(
        cls,
        culprit: Suspect,
        matches: list[tuple[FailedTest, list[str]]],
        window: Window,
        others: list[Suspect],
        footer: list[str],
    ) -> IssueDraft:
        marker = f"<!-- nightly-culprit:{culprit.label} -->"
        reasons = {reason for _, test_reasons in matches for reason in test_reasons}
        other_labels = ", ".join(other.label for other in others) or "none"
        lines = [
            marker,
            f"## Nightly external tests failing since {culprit.label}",
            "",
            f"{culprit.label} {culprit.title}, by {culprit.author_mention}",
            "",
            f"**Why {culprit.label}:** {cls.why(reasons)}",
            *cls.window_lines(window),
            f"**Other PRs in that window (no match):** {other_labels}",
            "",
            *cls.tests_table([test for test, _ in matches]),
            "",
            *footer,
        ]
        assignee = culprit.author if culprit.author and not culprit.is_bot else None
        title = f"Nightly external tests failing since {culprit.label}"
        return IssueDraft(marker=marker, title=title, body="\n".join(lines) + "\n", assignee=assignee)

    @classmethod
    def unmatched_draft(
        cls, test: FailedTest, window: Window, suspects: list[Suspect], footer: list[str]
    ) -> IssueDraft:
        marker = f"<!-- nightly-test:{test.key} -->"
        if window.last_green is None:
            why = "No green nightly run is old enough to compare with, so no PR could be checked."
        else:
            why = (
                "No PR merged between the last green and the first failing nightly changes this test's code or names "
                "it. The cause may be the provider or the model rather than a code change."
            )
        lines = [
            marker,
            f"## Nightly external test failing: `{test.label}`",
            "",
            why,
            "",
            *cls.window_lines(window),
            f"**PRs in that window:** {', '.join(suspect.label for suspect in suspects) or 'none'}",
            "",
            *cls.tests_table([test]),
            "",
            *footer,
        ]
        title = f"Nightly external test failing: {test.label}"
        return IssueDraft(marker=marker, title=title, body="\n".join(lines) + "\n", assignee=None)

    @staticmethod
    def module_statuses(modules: list[str], reports: dict[str, ModuleReport]) -> dict[str, str]:
        return {
            module: "failed"
            if reports.get(module, ModuleReport(tests=set(), failed=set())).failed
            else "passed"
            if module in reports
            else "no test report"
            for module in modules
        }

    @classmethod
    def drafts(cls, repo: str, current: NightlyRun, reports: Path, modules: list[str]) -> list[IssueDraft]:
        current_reports, failures = cls.read_reports(reports, modules)
        footer = cls.latest_run_lines(current, cls.module_statuses(modules, current_reports))
        history = [(run, cls.run_reports(repo, run, modules)) for run in cls.earlier_runs(repo, current)]
        suspects_by_window: dict[str, list[Suspect]] = {}
        culprits: dict[str, tuple[Suspect, Window, list[tuple[FailedTest, list[str]]]]] = {}
        drafts: list[IssueDraft] = []
        for test in failures:
            window = cls.window(test, current, history)
            window_key = window.model_dump_json()
            if window_key not in suspects_by_window:
                suspects_by_window[window_key] = cls.suspects(repo, window)
            suspects = suspects_by_window[window_key]
            matched = [(suspect, cls.match_reasons(test, suspect)) for suspect in suspects]
            matched = [(suspect, reasons) for suspect, reasons in matched if reasons]
            if not matched:
                drafts.append(cls.unmatched_draft(test, window, suspects, footer))
            for suspect, reasons in matched:
                culprits.setdefault(suspect.sha, (suspect, window, []))[2].append((test, reasons))
        for suspect, window, matches in culprits.values():
            others = [other for other in suspects_by_window[window.model_dump_json()] if other.sha != suspect.sha]
            drafts.insert(0, cls.culprit_draft(suspect, matches, window, others, footer))
        return drafts

    @classmethod
    def post(cls, repo: str, drafts: list[IssueDraft]) -> None:
        cls.gh(
            "label",
            "create",
            TRACKING_LABEL,
            "--repo",
            repo,
            "--force",
            "--description",
            "Nightly third-party provider tests",
            "--color",
            "D93F0B",
        )
        open_issues = json.loads(
            cls.gh(
                "issue",
                "list",
                "--repo",
                repo,
                "--label",
                TRACKING_LABEL,
                "--state",
                "open",
                "--limit",
                "200",
                "--json",
                "number,body",
            )
        )
        for draft in drafts:
            existing = next((issue["number"] for issue in open_issues if draft.marker in issue["body"]), None)
            if existing:
                cls.gh("issue", "comment", str(existing), "--repo", repo, "--body", draft.body)
                continue
            create = [
                "issue",
                "create",
                "--repo",
                repo,
                "--label",
                TRACKING_LABEL,
                "--title",
                draft.title,
                "--body",
                draft.body,
            ]
            if draft.assignee is None:
                cls.gh(*create)
                continue
            # Someone outside the repository cannot be assigned; the body still names them.
            assigned = subprocess.run(["gh", *create, "--assignee", draft.assignee], capture_output=True, text=True)
            if assigned.returncode != 0:
                cls.gh(*create)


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
