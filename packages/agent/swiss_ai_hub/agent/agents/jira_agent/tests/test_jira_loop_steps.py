"""A step-by-step turn from the message to its end: what the model sees, what the user reads, and what a calling agent
can act on."""

import asyncio
import logging
from typing import Any

import pytest
from llama_index.core.base.llms.types import MessageRole
from swiss_ai_hub.core.events.agent import LLMStopEvent, NoticeKind, RefusalReason, RefusalStopEvent, ResponseSchema

from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_selection import JiraTicketSelection
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_loop_bench import JiraLoopBench
from swiss_ai_hub.agent.capabilities.conversation.structured_answer import StructuredAnswer

pytestmark = pytest.mark.asyncio
COUNT = ("count_tickets", {"request": "all tickets"})
ANNA = {"accountId": "a-1", "displayName": "Anna Bär"}
SCHEMA = ResponseSchema(
    name="count",
    json_schema={"type": "object", "properties": {"tickets": {"type": "integer"}}, "required": ["tickets"]},
)


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch) -> JiraLoopBench:
    bench = JiraLoopBench(monkeypatch)
    _fill(bench)
    return bench


ACCOUNTS = [
    {"accountId": name, "key": name, "name": name, "displayName": "Bot", "timeZone": "Europe/Zurich"}
    for name in ("first-account", "other-account")
]


def _fill(bench: JiraLoopBench) -> None:
    bench.jira.add_issue("ENG-1", summary="Log in", status={"name": "Done"}, assignee=ANNA)
    bench.jira.add_issue("ENG-2", summary="Log out", issuetype={"name": "Bug"})


class TestAnAnswer:
    async def test_from_the_question_to_the_answer(self, bench: JiraLoopBench):
        bench.writes("")
        bench.turn_of([COUNT], "There are 2 tickets.")

        stop = await bench.run("How many tickets are there?")

        assert isinstance(stop, LLMStopEvent)
        assert (bench.text_of(stop), bench.streamed) == ("There are 2 tickets.", "There are 2 tickets.")
        assert bench.notices == []
        assert bench.model.offered[0] == ["find_tickets", "count_tickets", "read_tickets"]
        tool_message = bench.model.decisions[1][-1]
        assert tool_message.role == MessageRole.TOOL
        assert "Total: 2 tickets." in tool_message.content

    async def test_the_prompt(self, bench: JiraLoopBench):
        bench.jira.add_version("ENG", "9.9", release_date="2020-01-01")
        bench.jira.project_names["OPS"] = "Operations"
        bench.config = bench.config.model_copy(update={"response_instructions": "Answer {briefly}."})
        bench.writes("")
        bench.turn_of([COUNT], "2 tickets.")

        await bench.run("How many tickets are there?")

        system, question = bench.model.decisions[0]
        assert system.role == MessageRole.SYSTEM
        assert 'The projects you can read: ENG ("Project ENG"), OPS ("Operations"). Today is 20' in system.content
        assert "Overdue, latest first:\n- 9.9 of ENG: not released, overdue; release date 2020-01-01" in system.content
        assert "velocity, burndown" in system.content
        assert system.content.endswith("How to answer:\nAnswer {briefly}.")
        assert question.content == "How many tickets are there?"

    async def test_the_follow_ups_get_the_conversation_of_the_user(self, bench: JiraLoopBench):
        bench.writes("")
        bench.turn_of([("count_tickets", {"typed_jql": "JQL-1"})], "2 tickets match [JQL-1].")

        await bench.run("How many match project = ENG?")

        said = [message.content for message in bench.completed.answer.input_messages]
        assert said == ["How many match project = ENG?"]

    async def test_earlier_results_are_put_back(self, bench: JiraLoopBench):
        bench.writes("")
        bench.turn_of([COUNT], "There are 2 tickets.")
        await bench.run("How many tickets are there?")
        bench.turn_of("As I said, 2.")

        stop = await bench.run("How many tickets are there?", "There are 2 tickets.", "Are you sure?")

        assert any("Total: 2 tickets." in (message.content or "") for message in bench.model.decisions[-1])
        assert stop.notes == [
            "This answer comes from what was read earlier in this conversation. Nothing was read again."
        ]

    async def test_without_any_lookup_the_user_is_told(self, bench: JiraLoopBench):
        bench.turn_of("Hello!")

        stop = await bench.run("Hi")

        assert bench.notices == [(NoticeKind.FIELDS_NOT_READ, "No ticket was read for this answer.")]
        assert stop.notes == ["No ticket was read for this answer."]

    RELEASES = "This answer comes from Jira's list of releases; no ticket was read."

    @pytest.mark.parametrize(
        ("turns", "note"),
        [
            (["2.0 is due on 1 September."], RELEASES),
            (["No release is overdue."], "No ticket was read for this answer."),
            ([[COUNT], "2.0 has 2 tickets."], None),
        ],
    )
    async def test_an_answer_from_the_list_of_releases_says_so(
        self, bench: JiraLoopBench, turns: list[Any], note: str | None
    ):
        bench.jira.add_version("ENG", "2.0", release_date="2099-09-01")
        bench.writes("")
        bench.turn_of(*turns)

        stop = await bench.run("When is the next release?")

        assert stop.notes == ([note] if note else [])
        assert [message for _, message in bench.notices] == stop.notes

    async def test_an_earlier_lookup_wins_over_the_list_of_releases(self, bench: JiraLoopBench):
        bench.jira.add_version("ENG", "2.0", release_date="2099-09-01")
        bench.writes("")
        bench.turn_of([COUNT], "2 tickets.")
        await bench.run("How many tickets?")
        bench.turn_of("They are for 2.0.")

        stop = await bench.run("How many tickets?", "2 tickets.", "For which release?")

        assert stop.notes == [
            "This answer comes from what was read earlier in this conversation. Nothing was read again."
        ]

    async def test_at_its_limit_the_model_answers_with_what_it_has(self, bench: JiraLoopBench):
        limits = bench.config.tool_loop.model_copy(update={"max_iterations": 1})
        bench.config = bench.config.model_copy(update={"tool_loop": limits})
        bench.writes("")
        bench.turn_of([COUNT], "2 tickets.")

        stop = await bench.run("How many tickets are there?")

        assert bench.model.offered[-1] == []
        assert [kind for kind, _ in bench.notices] == [NoticeKind.STOPPED_EARLY]
        assert stop.notes == [bench.notices[0][1]]

    async def test_a_number_without_a_source_is_only_logged(
        self, bench: JiraLoopBench, caplog: pytest.LogCaptureFixture
    ):
        bench.writes("")
        bench.turn_of([COUNT], "There are 2 tickets, 17 of them old.")

        stop = await bench.run("How many tickets are there?")

        assert "numbers that no tool result has: 17" in caplog.text
        assert stop.notes == []


class TestLinksToTickets:
    SITE = "https://acme.atlassian.net/browse/"

    async def test_a_made_up_address_becomes_the_one_of_this_jira(self, bench: JiraLoopBench):
        bench.writes("")
        bench.turn_of([COUNT], "See [ENG-1](https://jira.made-up.example/browse/ENG-1).")

        stop = await bench.run("Which ticket is done?")

        assert bench.text_of(stop) == bench.streamed == f"See [ENG-1]({self.SITE}ENG-1)."

    async def test_an_address_the_model_read_stays(self, bench: JiraLoopBench):
        other = "https://jira.partner.example/browse/ENG-7"
        bench.jira.add_issue("ENG-3", summary=f"As in {other}")
        bench.writes("")
        bench.turn_of([("find_tickets", {"request": "all"})], f"See {other}.")

        stop = await bench.run("What does ENG-3 refer to?")

        assert bench.text_of(stop) == f"See {other}."

    async def test_rows_per_epic_come_with_the_address(self, bench: JiraLoopBench):
        epic = bench.jira.add_issue("ENG-9", summary="Checkout", issuetype={"name": "Epic", "hierarchyLevel": 1})
        parent = {"key": "ENG-9", "fields": {k: epic["fields"][k] for k in ("summary", "status", "issuetype")}}
        bench.jira.hit_of("ENG-1")["fields"]["parent"] = parent
        bench.writes("", "")
        by_epic = ("count_tickets", {"request": "all", "group_by": ["epic"]})
        bench.turn_of([by_epic, COUNT], "One epic.")

        await bench.run("How far are the epics?")

        with_epics, without = (message.content for message in bench.model.decisions[1][-2:])
        assert f"Link of a ticket: {self.SITE}<key>" in with_epics
        assert "Link of a ticket" not in without


class TestTypedJql:
    TYPED = 'project = ENG AND summary ~ "log \\"in\\""'

    async def test_the_model_never_sees_it_as_text_and_the_user_never_sees_the_placeholder(self, bench: JiraLoopBench):
        bench.turn_of([("count_tickets", {"typed_jql": "JQL-1"})], "For [JQL-1] there are 2 tickets.")

        stop = await bench.run(f"How many match {self.TYPED}?")

        assert bench.streamed == f"For {self.TYPED} there are 2 tickets."
        assert bench.text_of(stop) == bench.streamed
        assert bench.model.decisions[0][-1].content.startswith("How many match [JQL-1]?\n\n[JQL-1] stands for")
        assert f"({self.TYPED})" in bench.jira.sent_jql()[-1]
        assert not any("[JQL-1]" in note for note in stop.notes)

    async def test_a_condition_no_search_used_is_told(self, bench: JiraLoopBench):
        bench.writes("")
        bench.turn_of([COUNT], "2 tickets.")

        stop = await bench.run("How many match type = Bug?")

        assert stop.notes == ["No search used the condition you typed: type = Bug"]
        assert bench.notices == [(NoticeKind.QUERY_READING, stop.notes[0])]

    async def test_what_jira_refuses_is_told(self, bench: JiraLoopBench):
        bench.jira.unknown_jql_fields.add("nofield")
        bench.writes("")
        bench.turn_of([COUNT], "2 tickets.")

        stop = await bench.run("How many match nofield = 3?")

        assert stop.notes == ["Jira does not accept this as JQL, so I read it as ordinary text: nofield = 3"]

    async def test_in_json_its_quotes_are_escaped_and_the_kept_prompt_shows_it(self, bench: JiraLoopBench):
        bench.schema = SCHEMA
        bench.turn_of([("count_tickets", {"typed_jql": "JQL-1"})], '{"tickets": 2, "of": "[JQL-1]"}')

        stop = await bench.run(f"How many match {self.TYPED}?")

        assert '"of": "project = ENG AND summary ~ \\"log' in bench.text_of(stop)
        assert SCHEMA.validated(bench.text_of(stop))["tickets"] == 2
        kept = str(await bench.run_context.get(StructuredAnswer.PROMPT_KEY))
        assert kept
        assert "[JQL-1]" not in kept


class TestMyTickets:
    async def test_the_user_is_asked_for_the_name(self, bench: JiraLoopBench):
        bench.model.replies = ["yes"]

        stop = await bench.run("What are my tickets?")

        assert isinstance(stop, RefusalStopEvent)
        assert stop.reason == RefusalReason.UNKNOWN_VALUE
        assert bench.streamed.startswith("I do not know who you are in Jira.")
        assert bench.model.decisions == []

    async def test_without_a_clear_answer_no_ticket_is_read(self, bench: JiraLoopBench):
        bench.model.replies = ["", ""]

        stop = await bench.run("What are my tickets?")

        assert isinstance(stop, RefusalStopEvent)
        assert stop.reason == RefusalReason.INVALID_QUERY
        assert bench.streamed.startswith("I could not tell whether you mean your own tickets. Please name the person")
        assert bench.model.decisions == []

    async def test_a_word_alone_ends_nothing(self, bench: JiraLoopBench):
        bench.model.replies = ["no"]
        bench.writes("")
        bench.turn_of([COUNT], "2 tickets.")

        assert isinstance(await bench.run("Tell me how many tickets there are"), LLMStopEvent)


class TestWithoutAnAnswer:
    async def test_bad_credentials_end_before_the_model_is_asked(self, bench: JiraLoopBench):
        bench.jira.fail_next(401, times=5)

        stop = await bench.run("How many tickets?")

        assert (stop.reason, bench.model.decisions) == (RefusalReason.ACCESS_DENIED, [])

    async def test_nothing_found_keeps_the_words_of_the_model(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraLoopBench(monkeypatch, mandatory_filter='labels = "none"')
        _fill(bench)
        bench.writes("")
        bench.turn_of([COUNT], "No ticket matches.")

        stop = await bench.run("How many tickets?")

        assert (stop.reason, bench.text_of(stop)) == (RefusalReason.NO_MATCHES, "No ticket matches.")
        assert bench.streamed == "No ticket matches."

    async def test_nothing_found_is_an_answer_for_a_caller_that_asked_for_json(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraLoopBench(monkeypatch, mandatory_filter='labels = "none"')
        _fill(bench)
        bench.schema = SCHEMA
        bench.writes("")
        bench.turn_of([COUNT], '{"tickets": 0}')

        stop = await bench.run("How many tickets?")

        assert isinstance(stop, LLMStopEvent)
        assert bench.text_of(stop) == '{"tickets": 0}'

    @pytest.mark.parametrize(("schema", "text"), [(None, "Jan closed none."), (SCHEMA, '{"tickets": 0}')])
    async def test_a_person_who_changed_nothing_is_nothing_found(
        self, bench: JiraLoopBench, schema: ResponseSchema | None, text: str
    ):
        """Jan may well be assignee of a ticket: nobody can say that there is no Jan."""
        bench.jira.add_change("ENG-1", "2026-08-03T10:00:00.000+0000", ANNA, ("status", "To Do", "Done"))
        bench.schema = schema
        bench.turn_of([("count_tickets", {"change": "closed", "changed_by": "Jan"})], text)

        stop = await bench.run("How many tickets did Jan close?")

        assert bench.text_of(stop) == text
        assert getattr(stop, "reason", None) == (None if schema else RefusalReason.NO_MATCHES)

    @pytest.mark.parametrize("answers", [True, False], ids=["with an answer", "without a text"])
    @pytest.mark.parametrize(
        ("calls", "reason", "sentence"),
        [
            (
                [("count_tickets", {"assignee": "Zoe"})],
                RefusalReason.UNKNOWN_VALUE,
                'Among the tickets looked at, nobody whose name matches "Zoe" is assignee.',
            ),
            (
                [("read_tickets", {"keys": ["ENG-99"]})],
                RefusalReason.UNKNOWN_VALUE,
                "Ticket ENG-99 does not exist in ENG, OPS, or this assistant may not read it.",
            ),
            (
                [("count_tickets", {"typed_jql": "JQL-1"})],
                RefusalReason.INVALID_QUERY,
                "I do not know who you are in Jira. Please tell me your name as Jira shows it, then I can look "
                "for your tickets.",
            ),
            (
                [("count_tickets", {"typed_jql": "JQL-3"})],
                RefusalReason.INVALID_QUERY,
                "I could not look this up as asked.",
            ),
            ([("read_tickets", {})], RefusalReason.INVALID_QUERY, "I could not look this up as asked."),
        ],
    )
    async def test_what_our_own_code_refused_is_said_by_the_model(
        self, bench: JiraLoopBench, calls: list[Any], reason: RefusalReason, sentence: str, answers: bool
    ):
        """Jira rejected nothing there, and the model read why the call was refused."""
        bench.turn_of(calls, "I cannot tell, because ..." if answers else "")
        bench.model.finish_reason = "stop" if answers else "length"

        stop = await bench.run("How many match assignee = currentUser()?")

        assert isinstance(stop, RefusalStopEvent)
        assert stop.reason == reason
        assert bench.text_of(stop) == ("I cannot tell, because ..." if answers else sentence)
        assert bench.streamed == bench.text_of(stop)
        names_someone = "Zoe" in sentence
        assert ("No ticket was read for this answer." in stop.notes) is (answers and not names_someone)
        assert [bench.text_of(stop), *stop.notes].count(sentence) == (not answers or names_someone)

    async def test_an_answer_from_earlier_after_a_refused_call_says_so(self, bench: JiraLoopBench):
        bench.writes("")
        bench.turn_of([COUNT], "There are 2 tickets.")
        await bench.run("How many tickets?")
        bench.turn_of([("count_tickets", {"typed_jql": "JQL-3"})], "From before: 2 tickets, 1 is a bug, so 50 %.")

        stop = await bench.run("How many tickets?", "There are 2 tickets.", "And the share of bugs?")

        sentence = "This answer comes from what was read earlier in this conversation. Nothing was read again."
        assert stop.reason == RefusalReason.INVALID_QUERY
        assert bench.text_of(stop) == "From before: 2 tickets, 1 is a bug, so 50 %."
        assert stop.notes == [sentence]
        assert bench.notices == [(NoticeKind.FIELDS_NOT_READ, sentence)]

    @pytest.mark.parametrize("calls", [[COUNT], [("count_tickets", {"typed_jql": "JQL-3"}), COUNT]])
    async def test_a_limit_is_named_below_what_was_streamed(
        self, bench: JiraLoopBench, monkeypatch: pytest.MonkeyPatch, calls: list[Any]
    ):
        monkeypatch.setattr(JiraTicketSelection, "MOST_TICKETS", 1)
        bench.writes("")
        bench.turn_of(calls, "I cannot tell.")

        stop = await bench.run("How many tickets?")

        assert stop.reason == RefusalReason.TOO_MANY_RESULTS
        assert bench.text_of(stop).startswith("I cannot tell.\n\nMore than 1 tickets match your request")
        assert bench.streamed == bench.text_of(stop)

    async def test_a_query_jira_rejects_is_named_below_what_was_streamed(self, bench: JiraLoopBench):
        bench.jira.unknown_jql_fields.add("nofield")
        bench.writes(*["nofield = 1"] * bench.config.max_query_attempts)
        bench.turn_of([COUNT], "I cannot tell.")

        stop = await bench.run("How many tickets?")

        assert stop.reason == RefusalReason.INVALID_QUERY
        assert bench.text_of(stop).startswith("I cannot tell.\n\nI could not write a query Jira accepts")

    @pytest.mark.parametrize("answer", ["I cannot tell.", ""])
    async def test_a_query_that_is_never_written_is_no_empty_answer(self, bench: JiraLoopBench, answer: str):
        """A model whose thinking uses up the output limit writes no query at all, which reads as malformed."""
        bench.model.max_tokens = 4096
        bench.model._answers = [ValueError("no tool call")] * bench.config.max_query_attempts
        bench.turn_of([COUNT], answer)
        bench.model.finish_reason = "stop" if answer else "length"

        stop = await bench.run("How many tickets?")

        said = "I could not turn your request into a Jira query."
        assert isinstance(stop, RefusalStopEvent)
        assert stop.reason == RefusalReason.INVALID_QUERY
        assert bench.text_of(stop).startswith(f"{answer}\n\n{said}" if answer else said)
        assert bench.model.max_tokens == 4096, "what the model allows, not the 8192 a query may take"

    @pytest.mark.parametrize("answer", ["I could not count.", ""])
    async def test_a_model_that_cannot_be_reached_is_no_bad_query(
        self, bench: JiraLoopBench, caplog: pytest.LogCaptureFixture, answer: str
    ):
        """The raw text of such a failure can name a host or a key."""
        bench.model._answers = [RuntimeError("key sk-abc is over its budget at http://litellm:4000")]
        bench.turn_of([COUNT], answer)
        bench.model.finish_reason = "stop" if answer else "length"

        stop = await bench.run("How many tickets?")

        said = (
            "A lookup broke off for a technical reason. Please try again later; if it keeps happening, ask an "
            "administrator."
        )
        assert stop.reason == RefusalReason.SOURCE_UNAVAILABLE
        assert bench.text_of(stop) == (f"{answer}\n\n{said}" if answer else said)
        read = str(bench.model.decisions[-1])
        assert "The lookup broke off for a technical reason, and nothing was read." in read
        assert "sk-abc" not in read
        assert "sk-abc" in caplog.text
        assert any(record.exc_info for record in caplog.records)

    @pytest.mark.parametrize(
        ("again", "told"), [({"assignee": " 'Anna' "}, False), ({}, True)], ids=["the same call", "another call"]
    )
    async def test_a_lookup_that_worked_when_made_again_is_not_told(
        self, bench: JiraLoopBench, again: dict[str, str], told: bool
    ):
        bench.model._answers = [RuntimeError("no connection")]
        bench.writes("")
        first = ("count_tickets", {"request": "all", "assignee": "Anna"})
        bench.turn_of([first], [("count_tickets", {"request": "all", **again})], "1 ticket.")

        stop = await bench.run("How many tickets?")

        assert isinstance(stop, LLMStopEvent)
        assert [note.startswith("One lookup failed") for note in stop.notes] == ([True] if told else [])

    async def test_a_cancelled_call_stays_cancelled(self, bench: JiraLoopBench):
        bench.model._answers = [asyncio.CancelledError()]
        await bench.ask("How many tickets?")

        with pytest.raises(asyncio.CancelledError):
            await bench.call("count_tickets", request="all")

        assert await bench.records() == []

    async def test_a_share_the_profile_settles_keeps_the_correct_answer(self, monkeypatch: pytest.MonkeyPatch):
        bench = JiraLoopBench(monkeypatch, mandatory_filter="statusCategory != Done")
        _fill(bench)
        bench.writes("")
        bench.turn_of(
            [("count_tickets", {"request": "all", "share_of": "open_or_done=done"})],
            "This profile only sees open tickets.",
        )

        stop = await bench.run("What share is done?")

        assert (stop.reason, bench.text_of(stop)) == (
            RefusalReason.INVALID_QUERY,
            "This profile only sees open tickets.",
        )

    async def test_a_call_with_wrong_arguments_counts_as_an_invalid_query(self, bench: JiraLoopBench):
        bench.turn_of([("read_tickets", {})], "I cannot tell.")

        stop = await bench.run("How many tickets?")

        assert stop.reason == RefusalReason.INVALID_QUERY

    async def test_json_the_output_limit_cut_off_is_refused(self, bench: JiraLoopBench):
        bench.schema = SCHEMA
        bench.model.finish_reason = "length"
        bench.writes("")
        bench.turn_of([COUNT], '{"tick')

        stop = await bench.run("How many tickets?")

        assert stop.reason == RefusalReason.SELECTION_TOO_LARGE
        assert "the JSON you asked for would be incomplete" in bench.text_of(stop)


class TestNotesBesideAnAnswer:
    async def test_a_part_above_the_limit(self, bench: JiraLoopBench, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(JiraTicketSelection, "MOST_TICKETS", 1)
        bench.writes("")
        bench.turn_of([COUNT, ("read_tickets", {"keys": ["ENG-1"]})], "Many.")

        stop = await bench.run("How many tickets?")

        assert isinstance(stop, LLMStopEvent)
        assert stop.notes == [
            "One lookup matched more than 1 tickets and was not counted. If this answer adds up parts, the platform "
            "did not count that sum."
        ]

    async def test_a_failure_of_jira_beside_a_success(self, bench: JiraLoopBench):
        bench.turn_of([("read_tickets", {"keys": ["ENG-1"]})], [COUNT], "ENG-1 is done.")
        run_function = bench._answered

        async def then_jira_fails(call: Any, request: Any) -> Any:
            result = await run_function(call, request)
            bench.jira.fail_next(401, times=5)
            return result

        bench._answered = then_jira_fails

        stop = await bench.run("What about ENG-1?")

        assert isinstance(stop, LLMStopEvent)
        assert stop.notes[0].startswith("One lookup failed, so this answer may be incomplete. Jira rejected")

    async def test_words_in_comments(self, bench: JiraLoopBench):
        bench.jira.add_comment("ENG-1", "mypy again")
        bench.turn_of([("count_tickets", {"terms": ["mypy"], "terms_in": "comments"})], "1 ticket.")

        stop = await bench.run("Which mention mypy in a comment?")

        assert stop.notes == ["Jira itself searched the comments for words, so those numbers are approximate."]

    async def test_the_language_of_the_user(self, bench: JiraLoopBench):
        bench.locale = "de"
        bench.turn_of("Hallo!")

        stop = await bench.run("Hallo")

        assert stop.notes == ["Für diese Antwort wurde kein Ticket gelesen."]


class TestAProfileThatSeesOneSide:
    NOTE = "This assistant sees only finished tickets, so its numbers leave out open ones."

    async def test_the_note_stands_for_the_one_that_no_ticket_was_read(self, monkeypatch: pytest.MonkeyPatch):
        bench = self._bench(monkeypatch)
        bench.turn_of([("count_tickets", {"share_of": "open_or_done=done"})], "All of them, as I see no others.")

        stop = await bench.run("What share is done?")

        assert isinstance(stop, RefusalStopEvent)
        assert stop.notes == [self.NOTE]

    @staticmethod
    def _bench(monkeypatch: pytest.MonkeyPatch, mandatory_filter: str = "status = Done", **more: Any) -> JiraLoopBench:
        bench = JiraLoopBench(monkeypatch, mandatory_filter=mandatory_filter, **more)
        bench.jira.add_issue("ENG-1", status={"name": "Done"}, assignee=ANNA)
        return bench

    async def test_below_an_answer_once(self, monkeypatch: pytest.MonkeyPatch):
        bench = self._bench(monkeypatch)
        bench.writes("", "")
        bench.turn_of([COUNT, ("find_tickets", {"request": "all"})], "All tickets are done.")

        stop = await bench.run("How many tickets are done?")

        assert (type(stop), stop.notes) == (LLMStopEvent, [self.NOTE])
        assert [message for _, message in bench.notices] == [self.NOTE]
        counted, listed = (message.content for message in bench.model.decisions[1][-2:])
        assert "Only finished tickets are visible to this profile" in counted
        assert "Done: " not in counted + listed

    @pytest.mark.parametrize(
        "arguments",
        [
            {"request": "all", "group_by": ["open_or_done"]},
            {"request": "all", "group_by": ["nonsense"]},
            {"request": "all", "page": 7},
            {"assignee": "Zoe"},
        ],
        ids=["refused for the profile", "a wrong group", "a wrong argument", "an unknown name"],
    )
    async def test_beside_a_refusal(self, monkeypatch: pytest.MonkeyPatch, arguments: dict[str, Any]):
        bench = self._bench(monkeypatch)
        bench.turn_of([("count_tickets", arguments)], "I cannot tell.")

        stop = await bench.run("How many tickets are open?")

        assert isinstance(stop, RefusalStopEvent)
        assert stop.notes.count(self.NOTE) == 1

    async def test_when_nothing_was_found(self, monkeypatch: pytest.MonkeyPatch):
        bench = self._bench(monkeypatch)
        bench.writes("labels = nowhere")
        bench.turn_of([COUNT], "No ticket.")

        stop = await bench.run("How many tickets?")

        assert "Total: 0 tickets among those this assistant may see." in bench.model.decisions[1][-1].content
        assert stop.notes == [self.NOTE]

    async def test_in_the_language_of_the_user(self, monkeypatch: pytest.MonkeyPatch):
        bench = self._bench(monkeypatch, "resolution is EMPTY")
        bench.locale = "de"
        bench.writes("")
        bench.turn_of([COUNT], "Es ist 1 Ticket.")

        stop = await bench.run("Wie viele Tickets gibt es?")

        assert stop.notes == [
            "Dieser Assistent sieht nur Tickets ohne Lösung, in seinen Zahlen fehlen deshalb die mit einer Lösung."
        ]

    @pytest.mark.parametrize(
        ("mandatory_filter", "turns"),
        [
            ("type = Story", [[COUNT], "1 ticket."]),
            ("status = Done OR type = Story", [[COUNT], "1 ticket."]),
            ("status = Done", ["Hello."]),
            ("status = Done", [[("read_tickets", {"keys": ["ENG-1"]})], "It is done."]),
        ],
        ids=["another field", "both sides", "no call", "a single ticket"],
    )
    async def test_not_without_need(self, monkeypatch: pytest.MonkeyPatch, mandatory_filter: str, turns: list[Any]):
        bench = self._bench(monkeypatch, mandatory_filter)
        bench.writes("")
        bench.turn_of(*turns)

        stop = await bench.run("What is there?")

        assert "This assistant sees only" not in " ".join(stop.notes)

    async def test_the_status_list_is_read_only_for_a_filter_on_the_status(self):
        for mandatory_filter, asked in (("resolution = Fixed", False), ("", False), ("status = Done", True)):
            with pytest.MonkeyPatch.context() as patched:
                bench = self._bench(patched, mandatory_filter)
                bench.turn_of("Hello.")
                await bench.run("Hello")
                assert any(request.url.path.endswith("/status") for request in bench.jira.requests) is asked


class TestNamesNobodyHas:
    NOTES = {
        "assignee": 'Among the tickets looked at, nobody whose name matches "Anna" is assignee.',
        "reporter": 'Among the tickets looked at, nobody whose name matches "Anna" is reporter.',
        "changed_by": 'Among the tickets looked at, nobody whose name matches "Anna" made this change.',
    }

    @staticmethod
    def _call(argument: str, name: str = "Anna", **more: Any) -> tuple[str, dict[str, Any]]:
        change = {"change": "closed"} if argument == "changed_by" else {}
        return "count_tickets", {argument: name, **change, **more}

    @pytest.fixture
    def bench(self, monkeypatch: pytest.MonkeyPatch) -> JiraLoopBench:
        """Anna Bär has nothing to do with ENG-2; Jan has everything to do with it."""
        bench = JiraLoopBench(monkeypatch)
        jan = {"accountId": "j-1", "displayName": "Jan Test"}
        bench.jira.add_issue("ENG-2", assignee=jan, reporter=jan, labels=["api"])
        bench.jira.add_change("ENG-2", "2026-08-03T10:00:00.000+0000", jan, ("status", "To Do", "Done"))
        return bench

    @pytest.mark.parametrize("argument", NOTES)
    async def test_beside_a_call_that_found_tickets_and_beside_a_refusal(self, bench: JiraLoopBench, argument: str):
        bench.writes("")
        bench.turn_of([self._call(argument), self._call(argument), COUNT], "Anna has none, Jan has one.")
        stop = await bench.run("How many has Anna, and how many are there?")
        assert (type(stop), stop.notes) == (LLMStopEvent, [self.NOTES[argument]])
        assert [message for _, message in bench.notices] == stop.notes

        bench.turn_of([self._call(argument)], "Anna has none.")
        stop = await bench.run("How many has Anna?")
        assert isinstance(stop, RefusalStopEvent)
        assert stop.notes.count(self.NOTES[argument]) == 1

    @pytest.mark.parametrize("found_first", [True, False])
    @pytest.mark.parametrize("together", [True, False])
    @pytest.mark.parametrize("argument", NOTES)
    async def test_not_when_another_call_finds_her(
        self, bench: JiraLoopBench, argument: str, together: bool, found_first: bool
    ):
        bench.jira.add_issue("OPS-1", assignee=ANNA, reporter=ANNA, labels=["web"])
        bench.jira.add_change("OPS-1", "2026-08-03T10:00:00.000+0000", ANNA, ("status", "To Do", "Done"))
        missed = self._call(argument, typed_jql="JQL-1")
        found = self._call(argument, "Bär", typed_jql="JQL-2")
        calls = [found, missed] if found_first else [missed, found]
        bench.turn_of(*([calls] if together else [[call] for call in calls]), "One.")

        stop = await bench.run("With labels = api and with labels = web, how many has Anna?")

        assert self.NOTES[argument] not in stop.notes
        assert sorted(search.found for record in await bench.records() for search in record.names) == [[], ["Anna Bär"]]

    async def test_another_argument_or_another_name_does_not_count(self, bench: JiraLoopBench):
        bench.jira.hit_of("ENG-2")["fields"]["reporter"] = ANNA
        bench.turn_of([self._call("assignee"), self._call("reporter"), self._call("assignee", "Jan")], "Jan has one.")

        stop = await bench.run("How many has Anna, and how many has Jan?")

        assert stop.notes == [self.NOTES["assignee"]]

    async def test_the_same_name_in_small_letters_is_said_once(self, bench: JiraLoopBench):
        calls = [self._call("assignee"), self._call("assignee", "anna"), self._call("reporter", "ANNA")]
        bench.turn_of([*calls, COUNT], "Anna has none.")

        stop = await bench.run("How many has Anna?")

        assert stop.notes == [self.NOTES["assignee"], self.NOTES["reporter"].replace("Anna", "ANNA")]


class TestEarlierResults:
    @classmethod
    async def _second_turn(cls, bench: JiraLoopBench, **changed: Any) -> str:
        await cls._first_turn(bench)
        return await cls._next_turn(bench, **changed)

    @staticmethod
    async def _first_turn(bench: JiraLoopBench) -> None:
        bench.jira.add_issue("OPS-1", summary="Third")
        bench.writes("")
        bench.turn_of([("find_tickets", {"request": "all"})], "Three.")
        await bench.run("Which tickets?")

    @staticmethod
    async def _next_turn(bench: JiraLoopBench, **changed: Any) -> str:
        """What the model reads then, after the administrator changed the profile."""
        bench.config = bench.config.model_copy(update=changed)
        bench.turn_of("Third.")
        await bench.run("Which tickets?", "Three.", "What is OPS-1?")
        return str(bench.model.decisions[-1])

    async def test_they_are_at_hand_on_the_next_turn(self, bench: JiraLoopBench):
        assert "OPS-1 | " in await self._second_turn(bench)

    async def test_the_same_fields_in_another_order_change_nothing(self, bench: JiraLoopBench):
        prints = {
            bench.config.model_copy(update={"additional_fields": names}).boundary_fingerprint("a-1")
            for names in (["Effort", "Team"], ["team", " Effort", ""])
        }

        assert len(prints) == 1

    @pytest.mark.parametrize(
        "changed",
        [{"project_keys": ["ENG"]}, {"mandatory_filter": "type = Bug"}, {"additional_fields": ["Effort"]}],
        ids=["projects", "filter", "additional fields"],
    )
    async def test_they_do_not_survive_a_changed_profile(self, bench: JiraLoopBench, changed: dict[str, Any]):
        assert "OPS-1 | " not in await self._second_turn(bench, **changed)

    async def test_they_do_not_survive_another_site(self, bench: JiraLoopBench):
        other = bench.config.jira.model_copy(update={"base_url": "https://other.example.com"})
        config = bench.config.model_copy(update={"jira": other})

        assert config.boundary_fingerprint("a-1") != bench.config.boundary_fingerprint("a-1")

    @pytest.mark.parametrize("deployment", ["cloud", "data_center"])
    async def test_they_do_not_survive_another_account(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, deployment: str
    ):
        """It may have fewer rights."""
        caplog.set_level(logging.DEBUG)
        bench = self._signed_in(monkeypatch, deployment)
        await self._first_turn(bench)
        bench.jira.account = ACCOUNTS[1]

        assert "OPS-1 | " not in await self._next_turn(bench)
        events = [event.model_dump_json() for event in bench._published]
        kept = [await bench.thread_context.get_all(), await bench.run_context.get_all(), *events, caplog.text]
        assert "other-account" not in str(kept)

    @pytest.mark.parametrize("deployment", ["cloud", "data_center"])
    async def test_a_new_token_changes_nothing_and_shows_nowhere(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        bench = self._signed_in(monkeypatch, deployment)
        await self._first_turn(bench)
        renewed = bench.config.jira.model_copy(update={"api_token": "another"})

        assert "OPS-1 | " in await self._next_turn(bench, jira=renewed)
        assert "another" not in str(await bench.thread_context.get_all())

    async def test_an_account_without_an_id_is_a_malformed_answer(self, bench: JiraLoopBench):
        bench.jira.account = {"timeZone": "Europe/Zurich"}

        stop = await bench.run("Which tickets?")

        assert isinstance(stop, RefusalStopEvent)
        assert stop.reason == RefusalReason.SOURCE_ANSWER_MALFORMED
        assert bench.streamed.startswith("Jira answered in a way I cannot rely on")

    @staticmethod
    def _signed_in(monkeypatch: pytest.MonkeyPatch, deployment: str) -> JiraLoopBench:
        bench = JiraLoopBench(monkeypatch, deployment=deployment)
        _fill(bench)
        bench.jira.account = ACCOUNTS[0]
        return bench
