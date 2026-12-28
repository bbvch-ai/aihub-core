import time

import pytest
from swiss_ai_hub.core.jira import JiraProject, JiraVersion

from swiss_ai_hub.agent.agents.jira_agent.jira_project_clause import JiraProjectClause
from swiss_ai_hub.agent.agents.jira_agent.jira_unknown_value import JiraUnknownValue

_ALPHA = [JiraProject(key="ALPHA", name="Alpha Portal")]
_TWO = [*_ALPHA, JiraProject(key="BETA", name="Beta Mobile")]
_GHC = JiraProject(key="GHC", name="GitHub aihub-core (import)")
_MIL = JiraProject(key="MIL", name="GitHub milvus (import)")
_PYD = JiraProject(key="PYD", name="GitHub pydantic (import)")
_THREE = [_GHC, _MIL, _PYD]


@pytest.mark.parametrize(
    ("problem", "kind", "value"),
    [
        ("The value '2.1' does not exist for the field 'fixVersion'.", "version", "2.1"),
        ("The value '2.1' does not exist for the field 'fixversion'.", "version", "2.1"),
        ("The value '9' does not exist for the field 'affectedVersion'.", "version", "9"),
        ("The value 'GAMMA' does not exist for the field 'project'.", "project", "GAMMA"),
    ],
)
def test_jiras_sentence_for_a_missing_version_or_project_is_recognised(problem: str, kind: str, value: str):
    assert JiraUnknownValue.in_problems(["Something else.", problem]) == JiraUnknownValue(kind=kind, value=value)


@pytest.mark.parametrize(
    "problem",
    [
        "The value 'x' does not exist for the field 'labels'.",
        "Field 'statuz' does not exist or you do not have permission to view it.",
        "Der Wert '2.1' existiert nicht für das Feld 'fixVersion'.",
    ],
)
def test_other_problems_are_not_a_missing_value(problem: str):
    assert JiraUnknownValue.in_problems([problem]) is None


@pytest.mark.parametrize(
    ("condition", "value"),
    [
        ("project = BETA", "BETA"),
        ('project = "BETA" AND type = Bug', "BETA"),
        ("project in (alpha, 'BETA')", "BETA"),
        ("type = Bug AND PROJECT=beta", "beta"),
    ],
)
def test_a_project_outside_the_permitted_ones_is_found(condition: str, value: str):
    assert JiraUnknownValue.outside_projects(condition, _ALPHA) == [JiraUnknownValue(kind="project", value=value)]


@pytest.mark.parametrize(
    "condition",
    [
        "project = alpha",
        "project in (ALPHA)",
        "project != BETA",
        "project not in (BETA)",
        "project in projectsWhereUserHasPermission()",
        'summary ~ "project = BETA"',
        "type = Bug",
        "",
    ],
)
def test_permitted_negated_quoted_or_function_projects_are_not_outside(condition: str):
    assert JiraUnknownValue.outside_projects(condition, _ALPHA) == []


@pytest.mark.parametrize(
    ("condition", "value"),
    [("key = BETA-2", "BETA"), ('issue in (ALPHA-1, "beta-7")', "BETA"), ("issueKey = GAMMA-3", "GAMMA")],
)
def test_a_ticket_key_of_a_project_outside_the_permitted_ones_names_that_project(condition: str, value: str):
    assert JiraUnknownValue.outside_projects(condition, _ALPHA) == [JiraUnknownValue(kind="project", value=value)]


@pytest.mark.parametrize(
    ("condition", "named"),
    [
        ('key = "GHC-2646"', ["GHC-2646"]),
        ("issue in (ghc-1, GHC-2646) AND type = Bug", ["GHC-1", "GHC-2646"]),
        ("issueKey != GHC-2646", ["GHC-2646"]),
        ("id = GHC-2646", ["GHC-2646"]),
        ("key = GHC-9", []),
        ('key = "2646"', []),
        ("id = 10010", []),
        ('summary ~ "key = GHC-2646"', []),
        ("parent = GHC-2646", []),
        ("issuetype = Bug", []),
    ],
)
def test_only_ticket_keys_the_user_wrote_are_looked_up(condition: str, named: list[str]):
    asked = ["Is GHC-1 done, and who reported GHC-2646?"]

    assert JiraUnknownValue.named_tickets(condition, asked) == named


def test_a_ticket_key_is_named_only_whole():
    ticket = JiraUnknownValue(kind="ticket", value="GHC-26")

    assert ticket.named_in(["what about ghc-26?"])
    assert not ticket.named_in(["what about GHC-264?"])
    assert not ticket.named_in(["what about XGHC-26?"])


def test_a_value_is_named_by_the_user_only_when_it_is_in_what_they_wrote():
    unknown = JiraUnknownValue(kind="version", value="2.1")

    assert unknown.named_in(["Release notes for 2.1, please"])
    assert unknown.named_in(["nothing", "and in 2.1?"])
    assert not unknown.named_in(["Release notes for the June release"])


@pytest.mark.parametrize(
    ("value", "request_text", "known", "named"),
    [
        ("1.0", "what changed in 1.0.3?", ["1.0.3"], False),
        ("1.0", "what changed in 1.0.3?", ["1.1"], True),
        ("1.0", "what changed in 1.0.30?", ["1.0.3"], True),
        ("1.0", "what changed in 11.0?", ["11.0"], False),
        ("2.12", "notes for v2.12", ["2.11"], True),
        ("2.12", "what is in 2.12.", ["2.11"], True),
        ("0.327", "the release (0.327)", ["0.326"], True),
        ("0.327", "what is in 0.327-rc1", ["0.327-rc1"], False),
        ("0.327", "what is in 0.327-rc1", ["0.326"], True),
        ("2.6", "2.6.25 and 2.6.27", ["2.6.25", "2.6.27"], False),
        ("2.6", "2.6.25 and 2.6.27", ["2.6.25"], True),
        ("2.6.27", "2.6.25 and 2.6.27", ["2.6.25"], True),
        ("0.326", "release/0.326", ["0.325"], True),
        ("0.326", "aihub-0.326", ["0.325"], True),
        ("0.326", "aihub_0.326 / R0.326", ["0.325"], True),
        ("Frühling 2026", "was kam im Frühling 2026?", ["Herbst 2026"], True),
        ("Frühling", "was kam im Frühling 2026?", ["Frühling 2026"], False),
        ("2.0 LTS", 'what is in "2.0 LTS"?', ["2.0"], True),
        ("2.0", 'what is in "2.0 LTS"?', ["2.0 LTS"], False),
        ("1.0", "1.0.3 compared with 1.0", ["1.0.3"], True),
        ("2.1", "in 2.1er Release", ["2.0"], True),
        ("2.1", "2.1's bugs", ["2.0"], True),
        ("1.0", "what changed in v1.0.3?", ["1.0.3"], False),
        ("1.0", "what changed in 1.0.3\u2011rc1?", ["1.0.3"], True),
        ("1.0", "what changed in 1.0.3\u2010rc1?", ["1.0.3"], True),
        ("1.0", "what changed in 1.0.3\u2013rc1?", ["1.0.3"], True),
        ("1.0", "what changed in 1.0.3~rc1?", ["1.0.3"], True),
        ("1.0", "what changed in 1.0.3 beta?", ["1.0.3"], False),
        ("1.0", "what changed in **1.0.3**?", ["1.0.3"], False),
        ("1.0", "what changed in 1.0.3\u2014and why?", ["1.0.3"], False),
        ("1.0", "1.0.3\u20131.0.5", ["1.0.3", "1.0.5"], True),
        ("1.0", "1.0.3-1.0.5", ["1.0.3", "1.0.5"], True),
    ],
)
def test_a_version_counts_as_named_unless_it_lies_only_inside_a_longer_version_that_exists(
    value: str, request_text: str, known: list[str], named: bool
):
    """Inside a longer version that exists it is the model's slip and may be corrected; anywhere else, including
    inside a longer version that does not exist, the user may have meant it and the turn must not swap it."""
    assert JiraUnknownValue(kind="version", value=value).named_in([request_text], known) is named


def test_a_project_value_still_counts_as_named_inside_a_longer_word():
    """A word-start rule would miss "Kundenportal" for Portal and drop the project clause, reading every project."""
    assert JiraUnknownValue(kind="project", value="Portal").named_in(["Bugs im Kundenportal"], ["Portal 2.0"])
    assert JiraUnknownValue(kind="project", value="core").named_in(["which bugs affect the score?"])


_VERSIONS = [
    JiraVersion(id="10010", name="2.0", project="ALPHA"),
    JiraVersion(id="10020", name="Release 3", project="ALPHA"),
    JiraVersion(id="10030", name="2.0, hotfix", project="ALPHA"),
    JiraVersion(id="10040", name='2.0 "LTS"', project="ALPHA"),
    JiraVersion(id="10050", name="Release (beta)", project="ALPHA"),
    JiraVersion(id="10060", name="Bob's", project="ALPHA"),
]


@pytest.mark.parametrize(
    ("condition", "value"),
    [
        ('fixVersion = "2.1"', "2.1"),
        ("fixVersion = 2.1 AND issuetype = Bug", "2.1"),
        ('fixVersion in ("2.0", "2.1")', "2.1"),
        ("FIXVERSION != 4.0", "4.0"),
        ('fixVersion not in ("4.0")', "4.0"),
        ("affectedVersion = '2.1'", "2.1"),
        ('"Fix Version/s" = "2.1"', "2.1"),
        ("fixVersions = 99999", "99999"),
    ],
)
def test_a_version_the_permitted_projects_lack_is_found_in_the_condition(condition: str, value: str):
    assert JiraUnknownValue.missing_versions(condition, _VERSIONS) == [JiraUnknownValue(kind="version", value=value)]


@pytest.mark.parametrize(
    "condition",
    [
        'fixVersion = "2.0"',
        'fixVersion = "release 3"',
        "fixVersion = 10010",
        "fixVersion in releasedVersions()",
        "fixVersion = latestReleasedVersion(ALPHA)",
        "fixVersion is EMPTY",
        "fixVersion = EMPTY",
        'summary ~ "fixVersion = 2.1"',
        "prefixVersion = 2.1",
        "type = Bug",
    ],
)
def test_existing_versions_ids_functions_and_text_are_not_missing(condition: str):
    assert JiraUnknownValue.missing_versions(condition, _VERSIONS) == []


@pytest.mark.parametrize(
    "condition",
    [
        'fixVersion in ("2.0, hotfix", "Release 3")',
        'fixVersion = "2.0, hotfix"',
        "fixVersion = '2.0 \"LTS\"'",
        'fixVersion = "2.0 \\"LTS\\""',
        'fixVersion in ("Release (beta)", "2.0")',
        "fixVersion = 'Bob\\'s'",
        'fixVersion = "Bob\'s"',
        "fixVersion in (2.0, 'Release 3', 10010)",
    ],
)
def test_a_version_name_with_commas_quotes_or_parentheses_is_read_whole(condition: str):
    assert JiraUnknownValue.missing_versions(condition, _VERSIONS) == []


def test_a_value_after_a_name_with_parentheses_is_still_read():
    missing = JiraUnknownValue.missing_versions('fixVersion in ("Release (beta)", "9.9")', _VERSIONS)

    assert missing == [JiraUnknownValue(kind="version", value="9.9")]


def test_every_missing_value_is_found_and_the_one_the_user_named_is_chosen():
    missing = JiraUnknownValue.missing_versions('fixVersion in ("X1", "2.1")', _VERSIONS)

    assert [value.value for value in missing] == ["X1", "2.1"]
    assert JiraUnknownValue.first_named(missing, ["What is in 2.1?"]) == JiraUnknownValue(kind="version", value="2.1")
    assert JiraUnknownValue.first_named(missing, ["What is new?"]) is None


@pytest.mark.parametrize(
    "condition",
    [
        'fixVersion in (2.0, releasedVersions("ALPHA"))',
        'fixVersion in (releasedVersions("ALPHA"), "2.0")',
        "fixVersion in (releasedVersions(), unreleasedVersions('ALPHA'), 10010)",
    ],
)
def test_a_function_in_a_list_is_not_a_version(condition: str):
    assert JiraUnknownValue.missing_versions(condition, _VERSIONS) == []


def test_a_project_function_in_a_list_is_not_a_project():
    assert JiraUnknownValue.outside_projects('project in (ALPHA, projectsWhereUserHasRole("Dev"))', _ALPHA) == []


def test_a_value_after_a_function_is_still_read():
    missing = JiraUnknownValue.missing_versions('fixVersion in (releasedVersions("ALPHA"), "9.9")', _VERSIONS)

    assert missing == [JiraUnknownValue(kind="version", value="9.9")]
    assert JiraUnknownValue.first_named(missing, ["Released versions of ALPHA and 9.9"]) == missing[0]


@pytest.mark.parametrize(
    "condition",
    [
        "fixVersion = 9 AND " * 5000 + "type = Bug",
        "fixVersion in (" + '"a' * 50000,
        "fixVersion in (" + "a, " * 50000,
        'fixVersion = "' + "\\" * 100001,
        "fixVersion in (" + "x(" * 50000,
    ],
    ids=["many clauses", "open quote list", "no closing parenthesis", "escapes", "open calls"],
)
def test_a_long_malformed_condition_is_read_in_linear_time(condition: str):
    started = time.perf_counter()

    JiraUnknownValue.missing_versions(condition, _VERSIONS)
    JiraUnknownValue.outside_projects(condition, _ALPHA)
    JiraUnknownValue.word_clauses(condition, _THREE)
    JiraUnknownValue.restricts_to(condition, {"ALPHA"}, _TWO)
    JiraUnknownValue.restricts_to("(" * 50000 + "project = ALPHA" + ")" * 50000, {"ALPHA"}, _TWO)

    assert time.perf_counter() - started < 2


@pytest.mark.parametrize(
    ("project", "value"),
    [
        (_GHC, "aihub-core"),
        (_GHC, "aihub core"),
        (_MIL, "Milvus"),
        (_MIL, "MILVUS"),
        (_PYD, "pydantic"),
    ],
)
def test_a_word_of_a_permitted_projects_name_is_read_as_that_project(project: JiraProject, value: str):
    assert JiraUnknownValue.is_project_word(value, [project])
    assert JiraUnknownValue.project_keys(value, [project]) == [project.key]
    assert JiraUnknownValue.outside_projects(f'project = "{value}"', [project]) == []


@pytest.mark.parametrize(
    ("project", "value"),
    [
        (_GHC, "Milvus"),
        (_MIL, "aihub-core"),
        (_PYD, "aihub-core"),
        (_GHC, "AI Hub"),
        (_GHC, "MIL"),
        (_PYD, "pydantic-core"),
    ],
)
def test_a_value_matching_no_permitted_project_is_outside(project: JiraProject, value: str):
    assert not JiraUnknownValue.is_project_word(value, [project])
    assert JiraUnknownValue.project_keys(value, [project]) == []
    assert JiraUnknownValue.outside_projects(f'project = "{value}"', [project]) == [
        JiraUnknownValue(kind="project", value=value)
    ]


@pytest.mark.parametrize("project", _THREE)
def test_a_projects_key_or_full_name_is_permitted_and_no_word(project: JiraProject):
    for value in (project.key, project.name, project.key.lower()):
        assert not JiraUnknownValue.is_project_word(value, [project])
        assert JiraUnknownValue.project_keys(value, [project]) == [project.key]
        assert JiraUnknownValue.outside_projects(f'project = "{value}"', [project]) == []
    assert JiraUnknownValue.word_clauses(f'project = "{project.name}"', [project]) == []


@pytest.mark.parametrize(
    ("condition", "clause"),
    [
        (
            'project in ("aihub-core", "Milvus") AND fixVersion = "0.327"',
            JiraProjectClause(
                written='project in ("aihub-core", "Milvus")',
                negated=False,
                words=["aihub-core", "Milvus"],
                keys=["GHC", "MIL"],
            ),
        ),
        (
            'project in ("aihub-core", MIL)',
            JiraProjectClause(
                written='project in ("aihub-core", MIL)', negated=False, words=["aihub-core"], keys=["GHC", "MIL"]
            ),
        ),
        (
            'type = Bug AND project not in ("aihub-core")',
            JiraProjectClause(
                written='project not in ("aihub-core")', negated=True, words=["aihub-core"], keys=["GHC"]
            ),
        ),
        (
            'project != "milvus"',
            JiraProjectClause(written='project != "milvus"', negated=True, words=["milvus"], keys=["MIL"]),
        ),
    ],
)
def test_a_clause_is_read_once_for_all_its_values(condition: str, clause: JiraProjectClause):
    assert JiraUnknownValue.word_clauses(condition, _THREE) == [clause]


@pytest.mark.parametrize(
    "condition",
    ['summary ~ "project = aihub-core"', "project in (GHC, MIL)", "project not in (Unknown)", "type = Bug", ""],
)
def test_a_clause_without_a_word_of_a_name_needs_no_correction(condition: str):
    assert JiraUnknownValue.word_clauses(condition, _THREE) == []


@pytest.mark.parametrize(
    ("condition", "keys", "projects", "restricts"),
    [
        ('project in ("ALPHA") AND type = Bug', {"ALPHA"}, _TWO, True),
        ("(project = ALPHA AND type = Bug)", {"ALPHA"}, _TWO, True),
        ('project in ("ALPHA") && type = Bug', {"ALPHA"}, _TWO, True),
        ('project = "Alpha Portal"', {"ALPHA"}, _TWO, True),
        ("project in (alpha)", {"ALPHA"}, _TWO, True),
        ("project = MIL", {"GHC", "MIL"}, _THREE, True),
        ('project in ("ALPHA") AND type = Bug OR fixVersion = "2.0"', {"ALPHA"}, _TWO, False),
        ('project in ("ALPHA") || type = Bug', {"ALPHA"}, _TWO, False),
        ("NOT project = ALPHA", {"ALPHA"}, _TWO, False),
        ("! (project = BETA) AND type = Bug", {"ALPHA"}, _TWO, False),
        ("project = ALPHA AND project not in (ALPHA)", {"ALPHA"}, _TWO, False),
        ("project = ALPHA AND project != BETA", {"ALPHA"}, _TWO, False),
        ("project in (ALPHA, BETA)", {"ALPHA"}, _TWO, False),
        ("type = Bug AND (project = ALPHA OR project = BETA)", {"ALPHA"}, _TWO, False),
        ("type = Bug", {"ALPHA"}, _TWO, False),
        ('summary ~ "project = ALPHA"', {"ALPHA"}, _TWO, False),
        ("project = GAMMA AND type = Bug", {"ALPHA"}, _TWO, False),
        ("project = ALPHA AND project = ALPHA", {"ALPHA"}, _TWO, False),
    ],
)
def test_restricts_to_is_strict(condition: str, keys: set[str], projects: list[JiraProject], restricts: bool):
    assert JiraUnknownValue.restricts_to(condition, keys, projects) is restricts


@pytest.mark.parametrize(
    ("request_text", "condition", "named"),
    [
        ("Who reported GHC-49?", "key = GHC-49", set()),
        ("Compare GHC-49 with MIL-5", "", set()),
        ("Bugs in GHC 0.327", "", {"GHC"}),
        ("MIL bugs, not GHC", "project not in (GHC)", {"MIL"}),
        ("ghc bugs", "", set()),
        ("aihub-core bugs", 'project = "aihub-core"', {"GHC"}),
        ("bugs outside aihub-core", 'project != "aihub-core"', set()),
    ],
)
def test_n_counts_what_the_request_names(request_text: str, condition: str, named: set[str]):
    assert JiraUnknownValue.named_in_request(request_text, condition, _THREE) == named


def test_a_ticket_keys_project_is_read_upper_case():
    assert JiraUnknownValue.outside_projects('issue in ("beta-7", gamma-3, alpha-1)', _ALPHA) == [
        JiraUnknownValue(kind="project", value="BETA"),
        JiraUnknownValue(kind="project", value="GAMMA"),
    ]


NOT_FORMS = [
    'NOT project = "{word}" AND type = Bug',
    '!(project = "{word}") AND type = Bug',
    'type = Bug AND NOT (project in ("{word}"))',
]


@pytest.mark.parametrize("form", NOT_FORMS)
@pytest.mark.parametrize(("projects", "word", "key"), [([_GHC], "aihub-core", "GHC"), (_THREE, "Milvus", "MIL")])
def test_a_project_word_under_not_or_bang_is_an_exclusion(form: str, projects: list[JiraProject], word: str, key: str):
    condition = form.format(word=word)

    [clause] = JiraUnknownValue.word_clauses(condition, projects)

    assert (clause.negated, clause.words, clause.keys) == (True, [word], [key])
    assert JiraUnknownValue.named_in_request(f"Bugs outside {word}", condition, projects) == set()
    assert JiraUnknownValue.named_in_request(f"Bugs outside {key}", condition, projects) == set()


@pytest.mark.parametrize("form", NOT_FORMS)
def test_an_unmatched_project_under_not_is_left_to_jira(form: str):
    assert JiraUnknownValue.outside_projects(form.format(word="Unknown"), _ALPHA) == []


@pytest.mark.parametrize(
    "condition",
    ['NOTE project = "Milvus"', 'summary ~ "NOT" AND project = "Milvus"', 'status = "!" AND project = "Milvus"'],
)
def test_a_not_that_is_part_of_a_word_or_a_string_does_not_exclude(condition: str):
    [clause] = JiraUnknownValue.word_clauses(condition, _THREE)

    assert clause.negated is False


@pytest.mark.parametrize("condition", ["NOT project != GHC", "!(project != GHC)", 'NOT project not in ("GHC")'])
def test_a_negated_clause_under_not_or_bang_includes(condition: str):
    assert JiraUnknownValue.excluded_keys(condition, _THREE) == set()
    assert JiraUnknownValue.named_in_request("bugs", condition, _THREE) == set()


@pytest.mark.parametrize("condition", ['NOT project != "aihub-core"', '!(project not in ("aihub-core"))'])
def test_a_word_in_a_negated_clause_under_not_is_read_as_included(condition: str):
    [clause] = JiraUnknownValue.word_clauses(condition, _THREE)

    assert (clause.negated, clause.under_negation, clause.keys) == (False, True, ["GHC"])


@pytest.mark.parametrize(
    "condition",
    ['project = GHC AND "project" = MIL', "project = GHC AND 'project' != MIL", '"project" = GHC AND project = MIL'],
)
def test_a_quoted_project_field_counts_as_another_project_clause(condition: str):
    assert JiraUnknownValue.restricts_to(condition, {"GHC", "MIL"}, _THREE) is False


@pytest.mark.parametrize("condition", ['"project" in (GHC) AND type = Bug', "'project' = GHC"])
def test_a_quoted_project_field_can_be_the_restriction(condition: str):
    assert JiraUnknownValue.restricts_to(condition, {"GHC", "MIL"}, _THREE) is True


@pytest.mark.parametrize(
    ("condition", "negated"), [('"project" = "Milvus"', False), ("'project' not in ('Milvus')", True)]
)
def test_a_word_in_a_quoted_project_field_is_read(condition: str, negated: bool):
    [clause] = JiraUnknownValue.word_clauses(condition, _THREE)

    assert (clause.negated, clause.keys) == (negated, ["MIL"])


def test_a_word_meaning_every_project_names_none_of_them():
    assert JiraUnknownValue.named_in_request("GitHub bugs", 'project = "github"', _THREE) == set()
    assert JiraUnknownValue.named_in_request("GitHub bugs in MIL", 'project = "github"', _THREE) == {"MIL"}


@pytest.mark.parametrize(
    ("condition", "field", "negated", "values"),
    [
        ('type = Bug AND fixVersion = "2.0"', "issuetype", False, ["Bug"]),
        ('"issuetype" in ("Bug", "Story")', "issuetype", False, ["Bug", "Story"]),
        ("issueType != Bug", "issuetype", True, ["Bug"]),
        ("NOT component = Backend", "component", True, ["Backend"]),
        ("!(component in (Backend, UI))", "component", True, ["Backend", "UI"]),
        ('summary ~ "component = Backend"', "component", False, []),
        ("components = Backend", "component", False, []),
    ],
)
def test_the_values_of_a_field_are_read_quoted_or_not_with_their_polarity(
    condition: str, field: str, negated: bool, values: list[str]
):
    assert JiraUnknownValue.field_values(condition, field, negated) == values


def test_rejected_values_leave_versions_projects_and_keys_to_their_own_checks():
    problems = [
        "The value '2.1' does not exist for the field 'fixVersion'.",
        "The value 'GAMMA' does not exist for the field 'project'.",
        "The value 'Shipped' does not exist for the field 'status'.",
        "Field 'components' does not exist or you do not have permission to view it.",
    ]
    condition = 'fixVersion = "2.1" AND project = GAMMA AND status != Shipped AND components in (UI, API)'

    rejected = JiraUnknownValue.rejected_values(problems, condition)

    assert [(value.field, value.value, value.negated, value.missing_field) for value in rejected] == [
        ("status", "Shipped", True, False),
        ("components", "UI", False, True),
        ("components", "API", False, True),
    ]
    assert rejected[1].clause_values == ["UI", "API"]


@pytest.mark.parametrize(
    ("condition", "how"),
    [
        ('summary ~ "aihub-core" AND type = Bug', "summary ~"),
        ("text ~ 'aihub core'", "text ~"),
        ('summary ~ "rapid aihub"', None),
        ('summary ~ "the component = aihub-core"', "summary ~"),
    ],
)
def test_the_clause_holding_a_value_is_found_by_its_whole_words(condition: str, how: str | None):
    assert JiraUnknownValue.clause_holding("aihub-core", condition) == how


@pytest.mark.parametrize(
    ("condition", "words"),
    [
        ('(text ~ "invoice*" OR text ~ "Rechnung*") AND text ~ "ZIP"', ["invoice", "Rechnung", "ZIP"]),
        ('text ~ "import*" OR text ~ "Import*" OR text ~ "export"', ["import", "export"]),
        ('text ~ "import*" OR text ~ "export*" OR text ~ "Import*"', ["import", "export"]),
        ('text ~ "\\"same invoice\\""', ["same invoice"]),
        ('fixVersion = "2.0" AND text !~ "draft*"', []),
        ('issuetype = Bug AND NOT (text ~ "draft*")', []),
        ('issuetype = Bug AND NOT (text ~ "a*" OR (text ~ "draft*"))', []),
        ('NOT (text ~ "a*") AND text ~ "export"', ["export"]),
        ('fixVersion ~ "9.0*" AND component ~ "api*" AND "text" ~ "import"', ["import"]),
        ('summary = "a text ~ \\"b\\""', []),
        ('fixVersion = "2.0"', []),
        ("", []),
    ],
    ids=[
        "groups",
        "same_word_twice",
        "same_word_again_later",
        "phrase",
        "excluded",
        "under_not",
        "later_in_a_negated_group",
        "after_a_negated_group",
        "other_fields",
        "inside_a_string",
        "no_search",
        "every_ticket",
    ],
)
def test_the_words_a_condition_searches_for_are_read_without_the_ones_it_excludes(condition: str, words: list[str]):
    assert JiraUnknownValue.searched_words(condition) == words


@pytest.mark.parametrize(
    ("condition", "restricts"),
    [
        ('fixVersion = "4.0" AND (text ~ "CHF" OR text ~ "Betrag*")', True),
        ('text ~ "CHF" AND statusCategory = Done', True),
        ('text ~ "CHF" AND created >= -7d', True),
        ('text ~ "CHF" AND labels IS NOT EMPTY', True),
        ('project = ALPHA AND (text ~ "fixVersion = 4.0" OR NOT summary ~ "Betrag*")', False),
        ("", False),
    ],
)
def test_conditions_beside_the_words_are_noticed(condition: str, restricts: bool):
    assert JiraUnknownValue.restricts_beyond_text(condition) is restricts
