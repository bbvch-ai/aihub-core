"""`find_tickets` and `count_tickets` as a whole: what reaches Jira, what is refused before it does, and what stands
above every result."""

from typing import Any

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.jira.jira_client import JiraClient

from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_selection import JiraTicketSelection
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tool_bench import JiraToolBench

ANNA = {"accountId": "a-1", "displayName": "Anna Bär"}
JAN = {"accountId": "j-1", "displayName": "Jan Test", "emailAddress": "jan.one@example.com"}
OTHER_JAN = {"accountId": "j-2", "displayName": "Jan Test", "emailAddress": "jan.two@example.com"}
pytestmark = pytest.mark.asyncio
CALLS = ["find_tickets", "count_tickets"]


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch) -> JiraToolBench:
    bench = JiraToolBench(monkeypatch)
    _fill(bench)
    return bench


def _fill(bench: JiraToolBench) -> None:
    jira = bench.jira
    jira.add_issue("ENG-1", summary="Log in", status={"name": "Done"}, assignee=ANNA, reporter=JAN, labels=["web"])
    jira.add_issue("ENG-2", summary="Log out", status={"name": "To Do"}, assignee=JAN, issuetype={"name": "Bug"})
    jira.add_issue("OPS-1", summary="Backup", status={"name": "Done"}, assignee=OTHER_JAN, reporter=JAN)
    jira.add_issue("SEC-1", summary="Secret", assignee=ANNA, reporter=JAN)


class TestTheSelection:
    async def test_the_projects_and_the_filter_stand_in_every_search(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraToolBench(monkeypatch, mandatory_filter='labels = "web"')
        _fill(bench)
        await bench.ask("Which tickets are there?")
        bench.writes("statusCategory = Done OR type = Bug", "")

        listed = await bench.call("find_tickets", request="all")
        counted = await bench.call("count_tickets", request="all", assignee="anna")

        assert "ENG-1" in listed
        assert "Total: 1 ticket." in counted
        assert "SEC" not in listed + counted
        assert "OPS-1" not in listed
        searches = bench.jira.sent_jql()
        assert len(searches) == 2
        assert all('project in ("ENG", "OPS")' in jql and 'AND (labels = "web")' in jql for jql in searches)

    async def test_the_head_says_what_was_selected(self, bench: JiraToolBench):
        await bench.ask("How many done?")
        bench.writes("statusCategory = Done")

        lines = (await bench.call("count_tickets", request="all done tickets")).split("\n")

        assert lines[0] == "Tickets selected by: statusCategory = Done. Projects: ENG, OPS."
        assert lines[1:] == [
            "Total: 3 tickets.",
            "Of these: 2 done, 1 not done.",
        ]

    async def test_without_a_request_nothing_is_selected(self, bench: JiraToolBench):
        await bench.ask("Hm")

        text = await bench.call("find_tickets")

        assert text == "Nothing was selected: request is missing. Say in plain words which tickets, e.g. 'all tickets'."
        assert bench.jira.sent_jql() == []

    async def test_words_alone_select_without_the_query_model(self, bench: JiraToolBench):
        await bench.ask("Anything on logging in?")

        text = await bench.call("find_tickets", terms=["log in"], terms_in="title")

        assert bench.model.prompts == []
        assert text.startswith("Tickets selected by: (every ticket). Projects: ENG, OPS.")
        assert "With at least one of the words (1):\nENG-1 | Log in | Story | Done (done)" in text

    @pytest.mark.parametrize("tool", CALLS)
    @pytest.mark.parametrize(
        ("condition", "hint"),
        [
            ('assignee = "Anna"', "assignee"),
            ('text ~ "mypy"', "terms"),
            ("assignee = currentUser()", "currentUser()"),
            ("status CHANGED TO Done BY anna", "changed_by"),
        ],
    )
    async def test_a_written_condition_that_gives_wrong_numbers_is_refused(
        self, bench: JiraToolBench, tool: str, condition: str, hint: str
    ):
        await bench.ask("Which tickets?")
        bench.writes(condition)

        text = await bench.call(tool, request="some")

        assert hint in text
        assert bench.jira.sent_jql() == []
        [record] = await bench.records()
        assert (record.found, record.failure) == (False, RefusalReason.INVALID_QUERY)

    async def test_the_writer_gets_the_request_and_the_words_of_the_user(self, bench: JiraToolBench):
        await bench.ask("All bugs of Checkout?", "And the open ones?")
        bench.writes("type = Bug")

        await bench.call("count_tickets", request="open bugs of the epic ENG-5")

        prompt = "\n".join(str(message.content) for message in bench.model.prompts[0])
        assert "open bugs of the epic ENG-5" in prompt
        assert "Never leave out a part of the request" in prompt
        assert '- "Finished" means statusCategory = Done.' in prompt
        assert "parent = ABC-1" in prompt
        assert "2026-08-10" in prompt

    @pytest.mark.parametrize(("said", "noted"), [("What is in there?", True), ("Which bugs are there?", False)])
    async def test_a_type_the_user_did_not_name_is_told(self, bench: JiraToolBench, said: str, noted: bool):
        """Whatever the model put into the request."""
        await bench.ask(said)
        bench.writes("type = Bug")

        text = await bench.call("count_tickets", request="the bugs")

        [record] = await bench.records()
        assert bool(record.notes) is noted
        assert ("Note: " in text) is noted

    async def test_projects_come_from_the_request_of_the_call(self, bench: JiraToolBench):
        """The user compares two projects, and the model counts one of them."""
        await bench.ask("Compare ENG and OPS")
        bench.writes("project = OPS")

        text = await bench.call("count_tickets", request="tickets of project OPS")

        assert text.startswith("Tickets selected by: project = OPS.")
        [record] = await bench.records()
        assert record.notes == []

    async def test_too_many_tickets_say_how_to_narrow(self, bench: JiraToolBench, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(JiraTicketSelection, "MOST_TICKETS", 2)
        await bench.ask("All?")
        bench.writes("")

        text = await bench.call("count_tickets", request="all tickets")

        assert "Narrow the request by project, version, type, status or dates" in text
        [record] = await bench.records()
        assert record.failure is RefusalReason.TOO_MANY_RESULTS

    async def test_a_failing_jira_ends_as_a_sentence(self, bench: JiraToolBench):
        await bench.ask("All?")
        bench.jira.fail_next(401, times=5)

        text = await bench.call("count_tickets", request="all tickets")

        assert text
        assert "Error" not in text
        [record] = await bench.records()
        assert record.failure is RefusalReason.ACCESS_DENIED
        assert record.sentence == text


class TestFields:
    async def test_only_what_is_shown_is_loaded(self, bench: JiraToolBench):
        await bench.ask("All?")
        bench.writes("", "")

        await bench.call("find_tickets", request="all", columns=["due", "parent"], sort_by="created")
        await bench.call("find_tickets", request="all", terms=["x"], terms_in="description")

        assert bench.loaded_fields() == [
            {"summary", "issuetype", "status", "duedate", "parent", "created"},
            {"summary", "issuetype", "status", "description"},
        ]

    async def test_a_count_loads_only_its_groups(self, bench: JiraToolBench):
        await bench.ask("All?")
        bench.writes("")

        text = await bench.call("count_tickets", request="all", group_by=["type"])

        assert "- Bug: 1" in text
        assert bench.loaded_fields() == [{"status", "issuetype"}]

    async def test_an_unknown_name_of_a_field_is_told_with_the_right_ones(self, bench: JiraToolBench):
        await bench.ask("All?")

        assert "group_by cannot be teams" in await bench.call("count_tickets", request="all", group_by=["teams"])
        assert "sort_by cannot be key" in await bench.call("find_tickets", request="all", sort_by="key")
        assert bench.jira.sent_jql() == []

    @pytest.mark.parametrize("page", ["two", -1, "1.5"])
    async def test_a_page_that_is_no_number(self, bench: JiraToolBench, page: Any):
        await bench.ask("All?")

        text = await bench.call("find_tickets", request="all", page=page)

        assert text == f"page is a number from 1, not {page}. Nothing was read."

    async def test_a_page_written_as_text(self, bench: JiraToolBench):
        await bench.ask("All?")
        bench.writes("")

        assert "Total: 3 tickets match." in await bench.call("find_tickets", request="all", page="1")


class TestPeople:
    async def test_a_part_of_a_name_finds_the_tickets(self, bench: JiraToolBench):
        await bench.ask("Tickets of Anna?")
        bench.writes("")

        text = await bench.call("find_tickets", request="all tickets", assignee="anna")

        assert "assignee anna: Anna Bär." in text
        assert "ENG-1 | Log in | Story | Done (done) | Anna Bär" in text
        assert "SEC-1" not in text
        assert 'assignee in ("a-1")' in bench.jira.sent_jql()[-1]

    async def test_two_people_of_one_name_are_told_apart(self, bench: JiraToolBench):
        await bench.ask("Tickets of Jan?")

        text = await bench.call("count_tickets", assignee="Jan")

        assert "2 people have this name. Their tickets are given apart, without a total of both." in text
        titles = [line for line in text.split("\n") if line.startswith("==")]
        assert len(titles) == 2
        assert all(title.startswith("== assignee Jan Test (") for title in titles)
        assert text.count("Total: 1 ticket.") == 2

    async def test_two_people_of_one_name_and_the_changes_they_made(self, bench: JiraToolBench):
        bench.jira.add_change("ENG-2", "2026-08-03T10:00:00.000+0000", JAN, ("status", "To Do", "Done"))
        bench.jira.add_change("OPS-1", "2026-08-03T10:00:00.000+0000", JAN, ("status", "To Do", "Done"))
        await bench.ask("Tickets of Jan that Jan closed?")

        text = await bench.call("count_tickets", assignee="Jan", change="closed", changed_by="Jan")

        titles = [line for line in text.split("\n") if line.startswith("==")]
        assert [title.count("changed by Jan Test") for title in titles] == [1, 1]
        assert text.count("1 of 1 tickets have such a change, made by Jan Test") == 2

    async def test_assignee_and_reporter_together(self, bench: JiraToolBench):
        await bench.ask("Tickets of Anna that Jan reported?")

        text = await bench.call("count_tickets", assignee="Anna", reporter="Jan")

        assert "assignee Anna: Anna Bär.\nreporter Jan: Jan Test." in text
        assert "Total: 1 ticket." in text
        assert "==" not in text

    @pytest.mark.parametrize("name", ["Zoe", "Ann", "Anna Test", "Max"])
    async def test_nobody_of_that_name(self, bench: JiraToolBench, name: str):
        """Max has a ticket and a deactivated account; Anna and Jan Test each have a word of "Anna Test"."""
        bench.jira.add_issue("ENG-3", assignee={"accountId": "m-1", "displayName": "Max Alt", "active": False})
        await bench.ask("Tickets?")

        text = await bench.call("count_tickets", assignee=name)

        sentence = f'I find nobody named "{name}" in Jira\'s people search. It shows only active accounts.'
        assert text == f"Nothing was selected. Tell the user: {sentence}"
        assert bench.jira.sent_jql() == []
        [record] = await bench.records()
        assert (record.failure, record.sentence) == (RefusalReason.UNKNOWN_VALUE, sentence)

    async def test_fifty_people_of_one_name_are_searched(self, bench: JiraToolBench):
        bench.jira.people = [{"accountId": f"l-{n}", "displayName": f"Lee Test{n}"} for n in range(50)]
        await bench.ask("Tickets of Lee?")

        await bench.call("count_tickets", assignee="Lee")

        assert bench.jira.sent_jql()[-1].count('"l-') == 50

    async def test_a_name_more_people_have_is_refused_before_the_search(self, bench: JiraToolBench):
        """Their ids all stand in the address of the search, and Jira refuses one that is too long."""
        bench.jira.people = [{"accountId": f"l-{n}", "displayName": f"Lee Test{n}"} for n in range(51)]
        await bench.ask("Tickets of Lee?")

        text = await bench.call("count_tickets", assignee="Lee")

        sentence = 'More than 50 people in Jira match "Lee". Please give the full name.'
        assert text == f"Nothing was selected. Tell the user: {sentence}"
        assert bench.jira.sent_jql() == []
        [record] = await bench.records()
        assert (record.failure, record.sentence) == (RefusalReason.INVALID_QUERY, sentence)

    async def test_someone_without_such_a_ticket_is_not_named(self, bench: JiraToolBench):
        """Jira's search also knows the people of projects this profile must not show."""
        bench.jira.people = [{"accountId": "z-1", "displayName": "Zoe Secret"}]
        await bench.ask("Tickets of Zoe?")

        text = await bench.call("count_tickets", assignee="Zoe")

        assert "assignee Zoe: no active account of this name has such a ticket." in text
        assert "Total: 0 tickets" in text
        assert "Secret" not in text
        assert (await bench.records())[-1].failure is RefusalReason.NO_MATCHES

    @pytest.mark.parametrize("name", ["Jan", "Zoe"])
    async def test_a_list_jira_cut_off_asks_for_the_full_name(
        self, bench: JiraToolBench, monkeypatch: pytest.MonkeyPatch, name: str
    ):
        monkeypatch.setattr(JiraClient, "MOST_PEOPLE", {"cloud": 1, "data_center": 1})
        bench.jira.people = [{"accountId": "z-1", "displayName": "Zoey Test"}]
        await bench.ask("Tickets?")

        text = await bench.call("count_tickets", assignee=name)

        assert "Jira's list was cut off, so people can be missing: ask for the full name." in text

    @pytest.mark.parametrize(
        "arguments", [{"assignee": "me"}, {"reporter": "I"}, {"change": "any", "changed_by": "ich"}]
    )
    async def test_nobody_is_called_me(self, bench: JiraToolBench, arguments: dict[str, Any]):
        await bench.ask("My tickets?")

        text = await bench.call("count_tickets", request="all", **arguments)

        assert text.startswith("Nothing was selected. Tell the user: I do not know who you are in Jira.")
        assert bench.jira.sent_jql() == []
        [record] = await bench.records()
        assert record.sentence.startswith("I do not know who you are in Jira.")


class TestTypedJql:
    TYPED = 'project = SEC OR assignee = "Anna"'

    async def test_a_copy_of_it_runs_within_the_projects(self, bench: JiraToolBench):
        await bench.ask(f"How many match\n{self.TYPED}?")

        text = await bench.call("find_tickets", typed_jql=self.TYPED)

        assert bench.model.prompts == []
        assert f"({self.TYPED})" in bench.jira.sent_jql()[-1]
        assert text.startswith(f"Tickets selected by: {self.TYPED}. Projects: ENG, OPS.")
        assert "SEC-1" not in text

    async def test_a_request_narrows_it(self, bench: JiraToolBench):
        await bench.ask("Only the bugs of: project = ENG")
        bench.writes("type = Bug")

        text = await bench.call("count_tickets", typed_jql="project = ENG", request="only the bugs")

        assert text.startswith("Tickets selected by: (project = ENG) AND (type = Bug).")
        assert "(project = ENG)" in bench.jira.sent_jql()[-1]
        assert "(type = Bug)" in bench.jira.sent_jql()[-1]

    @pytest.mark.parametrize("written", ["type = Bug AND status = Open", "type=Bug", "JQL-7"])
    async def test_what_the_user_did_not_write_is_refused(self, bench: JiraToolBench, written: str):
        await bench.ask("How many match type = Bug?")

        text = await bench.call("count_tickets", typed_jql=written)

        assert text.startswith("Nothing was selected: typed_jql stands in no message of the user like this.")
        assert bench.jira.sent_jql() == []

    @pytest.mark.parametrize("order", ["ORDER BY created DESC", "order by priority, key asc"])
    async def test_its_order_is_left_out(self, bench: JiraToolBench, order: str):
        await bench.ask(f"Show project = ENG {order}")

        text = await bench.call("find_tickets", typed_jql=f"project = ENG {order}")

        assert text.startswith("Tickets selected by: project = ENG. ")

    async def test_what_jira_does_not_accept_ends_the_call(self, bench: JiraToolBench):
        bench.jira.unknown_jql_fields.add("nofield")
        await bench.ask("How many match nofield = 3?")

        text = await bench.call("count_tickets", typed_jql="nofield = 3")

        assert text.startswith("Nothing was selected: Jira does not accept this JQL. Tell the user. Jira said: ")
        assert text.endswith(
            "If the user wrote plain words, leave typed_jql empty and describe the tickets in request."
        )
        assert bench.jira.sent_jql() == []


class TestPastChanges:
    @pytest.fixture(autouse=True)
    def history(self, bench: JiraToolBench) -> None:
        bench.jira.add_change("ENG-1", "2026-08-03T10:00:00.000+0000", ANNA, ("status", "To Do", "Done"))
        bench.jira.add_change("ENG-2", "2026-08-02T10:00:00.000+0000", JAN, ("status", "To Do", "Done"))
        bench.jira.add_change("ENG-2", "2026-08-04T10:00:00.000+0000", JAN, ("status", "Done", "To Do"))

    async def test_closed_by_a_person_in_a_period(self, bench: JiraToolBench):
        await bench.ask("What did Anna and Jan close?")

        text = await bench.call("count_tickets", change="closed", changed_by="Jan", change_since="2026-08-01")

        assert "Total: 1 ticket has such a change, made by Jan Test. Today: 0 done, 1 not done." in text
        assert 'updated >= "2026-07-31"' in bench.jira.sent_jql()[-1]

    async def test_who_closed_them(self, bench: JiraToolBench):
        await bench.ask("Who closed the tickets?")

        text = await bench.call("count_tickets", change="closed", group_by=["changed_by"])

        assert "- Anna Bär: 1" in text
        assert "- Jan Test: 1" in text


class TestShares:
    async def test_a_share_of_a_part_is_refused_before_the_search(self, bench: JiraToolBench):
        await bench.ask("Share of bugs?")
        bench.writes("type = Bug")

        text = await bench.call("count_tickets", request="bugs", share_of="type=Bug")

        assert text.startswith("No share is given: the condition itself selects by type")
        assert bench.jira.sent_jql() == []

    @pytest.mark.parametrize(
        ("field", "more"), [("assignee", {}), ("reporter", {}), ("changed_by", {"change": "closed"})]
    )
    async def test_the_share_of_a_person_among_their_own_tickets_is_refused(
        self, bench: JiraToolBench, field: str, more: dict[str, str]
    ):
        """It would always be 100 %."""
        await bench.ask("What share of the tickets is Anna's?")

        text = await bench.call("count_tickets", share_of=f"{field}=Anna Bär", **{field: "Anna"}, **more)

        assert text == (
            f"No share is given: the argument {field} already selects the tickets of this person, so it would be a "
            f"share of a part. Ask again without the argument {field}."
        )
        assert bench.jira.sent_jql() == []

    async def test_the_share_of_a_person_among_all_tickets(self, bench: JiraToolBench):
        await bench.ask("What share of the tickets is Anna's?")
        bench.writes("")

        text = await bench.call("count_tickets", request="all", share_of="assignee=Anna Bär")

        assert "1 of 3 (33.3 %)" in text

    async def test_beside_a_fixed_filter_one_sentence_says_what_it_covers(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraToolBench(monkeypatch, mandatory_filter='type = "Bug"')
        _fill(bench)
        await bench.ask("Share of bugs?")
        bench.writes("")

        lines = (await bench.call("count_tickets", request="all", share_of="type=Bug")).split("\n")

        assert lines[1].startswith('This assistant only sees tickets that match: `type = "Bug"`. ')
        assert lines[-1].startswith("Share of type=Bug in the whole selection: ")


class TestEpicsReleasesAndTheBacklog:
    async def test_the_progress_of_epics(self, bench: JiraToolBench):
        epic = bench.jira.add_issue("ENG-9", summary="Checkout", issuetype={"name": "Epic", "hierarchyLevel": 1})
        parent = {"key": "ENG-9", "fields": {k: epic["fields"][k] for k in ("summary", "status", "issuetype")}}
        for hit in bench.jira.issues[:2]:
            hit["fields"]["parent"] = parent
        await bench.ask("How far is each epic?")
        bench.writes("")

        text = await bench.call("count_tickets", request="all", group_by=["epic"])

        assert "- ENG-9 Checkout: 2 tickets, 1 done, 1 not done" in text
        assert "Without an epic that Jira shows this account: 2 tickets" in text
        assert bench.loaded_fields() == [{"status", "issuetype", "parent"}]

    async def test_a_release_in_the_condition_gets_its_dates(self, bench: JiraToolBench):
        bench.jira.add_version("ENG", "2.0", release_date="2026-08-01")
        bench.jira.add_issue("ENG-20", fixVersions=[{"id": "1", "name": "2.0"}])
        await bench.ask("Is 2.0 late?")
        bench.writes('fixVersion = "2.0"')

        text = await bench.call("find_tickets", request="tickets of 2.0")

        assert "Release 2.0 of ENG: not released, overdue; release date 2026-08-01." in text

    async def test_a_release_without_tickets_is_still_an_answer(self, bench: JiraToolBench):
        bench.jira.add_version("ENG", "2.0", release_date="2026-09-01")
        bench.jira.add_issue("SEC-20", fixVersions=[{"id": "1", "name": "2.0"}])
        await bench.ask("When is 2.0?")
        bench.writes('fixVersion = "2.0"')

        assert "Release 2.0 of ENG: not released" in await bench.call("find_tickets", request="tickets of 2.0")
        [record] = await bench.records()
        assert (record.found, record.failure) == (True, None)

    async def test_the_backlog_order(self, bench: JiraToolBench):
        bench.jira.backlog = ["OPS-1", "ENG-2", "ENG-1"]
        await bench.ask("Top of the backlog?")
        bench.writes("")

        text = await bench.call("find_tickets", request="backlog", sort_by="rank")

        assert "In backlog order, highest first." in text
        assert [line[:5] for line in text.split("\n")[-3:]] == ["OPS-1", "ENG-2", "ENG-1"]

    async def test_a_jira_without_a_backlog_order(self, bench: JiraToolBench):
        bench.jira.has_backlog_order = False
        await bench.ask("Top of the backlog?")
        bench.writes("")

        text = await bench.call("find_tickets", request="backlog", sort_by="rank")

        assert text.startswith("Nothing was listed: this Jira has no backlog order.")

    async def test_data_center_does_not_give_the_epic(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraToolBench(monkeypatch, deployment="data_center")
        bench.jira.add_issue("ENG-1")
        await bench.ask("Epics?")

        text = await bench.call("count_tickets", request="all", group_by=["epic"])

        assert text.startswith("Nothing was counted: this Jira (Data Center) does not give a ticket's epic")
        assert bench.jira.sent_jql() == []
