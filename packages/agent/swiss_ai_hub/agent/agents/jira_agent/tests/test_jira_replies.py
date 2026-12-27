"""Every turn without an answer, in every language: the sentence the user reads, the reason a caller acts on, and
Jira's own text kept to the log."""

import logging
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
import yaml
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.events.agent import RefusalReason, RefusalStopEvent
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString
from swiss_ai_hub.core.jira import (
    JiraAuthenticationError,
    JiraConfigurationError,
    JiraConnectionConfig,
    JiraError,
    JiraInvalidQueryError,
    JiraMalformedAnswerError,
    JiraProjectNotFoundError,
    JiraRequestError,
    JiraTicket,
    JiraTooManyTicketsError,
    JiraVersion,
)

import swiss_ai_hub.agent.agents.jira_agent  # noqa: F401  (loads the agent translations)
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_reply import JiraAgentReply
from swiss_ai_hub.agent.agents.jira_agent.jira_answer_writer import JiraAnswerWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_query_writer import JiraQueryWriter
from swiss_ai_hub.agent.agents.jira_agent.jql_reading import JqlReading
from swiss_ai_hub.agent.agents.jira_agent.jql_source import JqlSource
from swiss_ai_hub.agent.agents.jira_agent.tests.fake_jira_session import FakeJiraSession
from swiss_ai_hub.agent.agents.jira_agent.tests.scripted_query_model import ScriptedQueryModel

LOCALES = ["en", "de", "fr", "it"]
SECRET = "jira-internal.corp:8443 labels = secret-customer"

ERRORS: list[tuple[JiraError, RefusalReason, str]] = [
    (JiraAuthenticationError(SECRET, 401), RefusalReason.ACCESS_DENIED, "access_denied"),
    (JiraProjectNotFoundError("ALPHA", SECRET), RefusalReason.INVALID_CONFIGURATION, "project_not_found"),
    (
        JiraProjectNotFoundError("ALPHA", SECRET, renamed_to="ALP"),
        RefusalReason.INVALID_CONFIGURATION,
        "project_renamed",
    ),
    (JiraInvalidQueryError([SECRET], clause_index=0), RefusalReason.INVALID_CONFIGURATION, "invalid_filter"),
    (JiraInvalidQueryError([SECRET], clause_index=1), RefusalReason.INVALID_QUERY, "invalid_query"),
    (JiraInvalidQueryError([SECRET]), RefusalReason.INVALID_QUERY, "invalid_query"),
    (JiraMalformedAnswerError(f"HTML from {SECRET}"), RefusalReason.SOURCE_ANSWER_MALFORMED, "malformed_answer"),
    (JiraTooManyTicketsError(300, 512), RefusalReason.TOO_MANY_RESULTS, "too_many_tickets"),
    (JiraConfigurationError([f"{SECRET} is internal"]), RefusalReason.INVALID_CONFIGURATION, "invalid_configuration"),
    (
        JiraRequestError(f"503 from {SECRET}", 503, "/rest/api/2/search", SECRET),
        RefusalReason.SOURCE_UNAVAILABLE,
        "jira_unavailable",
    ),
]


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize(("error", "reason", "key"), ERRORS, ids=[key for _, _, key in ERRORS])
def test_each_jira_error_has_its_own_sentence_and_reason(
    error: JiraError, reason: RefusalReason, key: str, locale: str
):
    t = LocaleHandler(locale)

    reply = JiraErrorReply.from_error(error, t)

    assert reply.reason == reason
    assert "agent.jira_agent" not in reply.message, "the sentence is translated"
    assert reply.message.startswith(
        t(f"agent.jira_agent.messages.{key}", project="ALPHA", renamed="ALP", limit=300)[:10]
    )
    assert SECRET not in reply.message
    assert reply.detail == str(error)


@pytest.mark.parametrize("locale", LOCALES)
def test_every_message_and_prompt_is_translated(locale: str):
    t = LocaleHandler(locale)
    english = LocaleHandler("en")
    for key in (
        "messages.incomplete",
        "messages.incomplete_hint",
        "messages.unread_fields",
        "messages.no_matches",
        "messages.no_matches_words",
        "messages.no_matches_words_restricted",
        "messages.unknown_version",
        "messages.unknown_ticket",
        "messages.unknown_project",
        "messages.project_word_unresolved",
        "messages.note_clause_dropped",
        "messages.note_value_is_project",
        "messages.note_field_missing",
        "messages.note_exclusion_dropped",
        "messages.note_narrowed",
        "messages.note_value_replaced",
        "messages.note_value_moved",
        "messages.note_project_word",
        "messages.note_issue_type_read",
        "messages.note_issue_type_read_alone",
        "messages.note_issue_type_read_chosen",
        "prompt.query_rules",
        "prompt.correct_query_rule",
        "prompt.correct_local_problems",
        "prompt.project_outside",
        "prompt.project_word_only",
        "prompt.project_word_some",
        "prompt.project_word_negated",
        "prompt.project_word_under_not",
        "prompt.project_exclusion_lost",
        "prompt.project_restrict",
        "prompt.query_issue_types",
        "prompt.issue_types_not_listed",
    ):
        translated = t(f"agent.jira_agent.{key}")
        assert not translated.startswith("agent.jira_agent"), f"{locale} lacks {key}"
        if locale != "en":
            assert translated != english(f"agent.jira_agent.{key}")


@pytest.mark.parametrize("locale", LOCALES)
def test_no_message_is_marked_up_since_notices_are_shown_apart_from_the_answer(locale: str):
    translations = Path(swiss_ai_hub.agent.agents.jira_agent.__file__).parents[2] / "i18n/translations/agent"
    messages = yaml.safe_load((translations / f"jira_agent.{locale}.yml").read_text(encoding="utf-8"))["messages"]

    assert [key for key, message in messages.items() if "*" in message] == []


def test_the_malformed_answer_sentence_keeps_the_url_hint():
    reply = JiraErrorReply.from_error(JiraMalformedAnswerError("HTML"), LocaleHandler("en"))

    assert "sign-in page or a proxy" in reply.message


@pytest.mark.asyncio
async def test_a_refusal_streams_its_sentence_and_ends_on_it_with_jiras_text_only_in_the_log(caplog):
    displayer = AsyncMock()
    reply = JiraErrorReply.from_error(JiraInvalidQueryError([SECRET], clause_index=0), LocaleHandler("de"))
    history = [ChatMessage(role=MessageRole.USER, content="Was ist neu in 2.0?")]

    with caplog.at_level(logging.WARNING):
        completion = await JiraAgentReply.refuse(reply, history, displayer, "JiraAgent", LocaleHandler("de"))

    stop = completion.stop
    assert isinstance(stop, RefusalStopEvent)
    assert stop.reason == RefusalReason.INVALID_CONFIGURATION
    streamed = "".join(call.args[0] for call in displayer.display_chunk.await_args_list)
    assert stop.output_messages[0].content == streamed == reply.message
    assert completion.answer.output_messages[0].content == reply.message
    assert completion.answer.input_messages[0].content == "Was ist neu in 2.0?"
    assert SECRET not in streamed
    assert SECRET in caplog.text


class _Outcomes:
    """The refusals the query and answer steps build themselves, rather than from a `JiraError`, in one locale."""

    VERSIONS = [
        JiraVersion(id="10010", name="2.0", project="ALPHA"),
        JiraVersion(id="10020", name="3.0", project="ALPHA"),
    ]

    def __init__(self, locale: str):
        self.t = LocaleHandler(locale)

    async def unknown(self, condition: str, versions: list[JiraVersion]) -> JiraErrorReply:
        session = FakeJiraSession(versions=versions)
        model = ScriptedQueryModel(JqlReading(condition=condition, source=JqlSource.USER))
        return await JiraQueryWriter(session, _config(), model, AsyncMock(), self.t).write(condition, [], date.today())

    def answer_prompt(self, window: int, **config: Any) -> JiraErrorReply:
        tickets = [_ticket(101, "Some words. " * 400), *(_ticket(200 + n, "Some words. " * 120) for n in range(10))]
        question = [ChatMessage(role=MessageRole.USER, content="Release notes for 2.0")]
        with patch.object(LLMConfig, "get_model_info", return_value={"model_info": {"max_input_tokens": window}}):
            return JiraAnswerWriter(_config(**config), AsyncMock(), self.t).prompt("", tickets, question)


def _config(**overrides: Any) -> JiraAgentConfig:
    fields: dict[str, Any] = {
        "agent_id": "jira-test",
        "name": LocaleString(en="Jira"),
        "description": LocaleString(en="Reads Jira."),
        "llm": LLMConfig(model_name="text-generation/gemma-4-31B-it"),
        "jira": JiraConnectionConfig(base_url="https://jira.example.com", deployment="data_center", api_token=SECRET),
        "project_keys": ["ALPHA"],
        "mandatory_filter": 'labels = "customer-visible"',
    }
    return JiraAgentConfig(**{**fields, **overrides})


def _ticket(number: int, description: str) -> JiraTicket:
    key = f"ALPHA-{number}"
    url = f"https://jira.example.com/browse/{key}"
    return JiraTicket(key=key, url=url, project="ALPHA", issue_type="Bug", summary=key, description=description)


def _translated(reply: JiraErrorReply, locale: str, english: JiraErrorReply, *values: str) -> None:
    assert "agent.jira_agent" not in reply.message
    assert "%{" not in reply.message, "every placeholder is filled"
    assert SECRET not in reply.message
    assert all(value in reply.message for value in values)
    if locale != "en":
        assert reply.message != english.message


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", LOCALES)
async def test_an_unknown_version_or_project_is_refused_in_every_language(locale: str):
    english, outcomes = _Outcomes("en"), _Outcomes(locale)
    cases = [
        ('fixVersion = "2.1"', _Outcomes.VERSIONS, ("2.1", "ALPHA", "3.0, 2.0")),
        ('fixVersion = "2.1"', [], ("2.1", "ALPHA")),
        ("project = BETA", _Outcomes.VERSIONS, ("BETA", "ALPHA (Alpha Portal)")),
    ]
    for condition, versions, values in cases:
        reply = await outcomes.unknown(condition, versions)

        assert reply.reason == RefusalReason.UNKNOWN_VALUE
        _translated(reply, locale, await english.unknown(condition, versions), *values)


@pytest.mark.parametrize("locale", LOCALES)
def test_an_unresolved_project_condition_is_refused_in_every_language(locale: str):
    def reply(language: str) -> JiraErrorReply:
        return JiraErrorReply.of(
            "project_word_unresolved",
            RefusalReason.INVALID_QUERY,
            LocaleHandler(language),
            requested="aihub-core",
            keys="GHC",
        )

    _translated(reply(locale), locale, reply("en"), "aihub-core", "GHC")


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("mandatory_filter", ['labels = "customer-visible"', ""])
def test_no_matches_is_refused_in_every_language(locale: str, mandatory_filter: str):
    reply = JiraErrorReply.no_matches(mandatory_filter, ["ALPHA", "BETA"], LocaleHandler(locale))
    english = JiraErrorReply.no_matches(mandatory_filter, ["ALPHA", "BETA"], LocaleHandler("en"))

    assert reply.reason == RefusalReason.NO_MATCHES
    _translated(reply, locale, english, "ALPHA, BETA")


@pytest.mark.parametrize("locale", LOCALES)
def test_no_matches_after_a_word_search_names_the_words_it_searched_in_every_language(locale: str):
    def reply(language: str, words: tuple[str, ...] = ("invoice", "Rechnung")) -> JiraErrorReply:
        return JiraErrorReply.no_matches("", ["ALPHA"], LocaleHandler(language), words)

    _translated(reply(locale), locale, reply("en"), "ALPHA", '"invoice", "Rechnung"')
    assert reply(locale).message.startswith(reply(locale, ()).message)


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize(
    ("window", "config", "reason", "values"),
    [
        (3000, {}, RefusalReason.SELECTION_TOO_LARGE, ("11", "ALPHA-101")),
        (1500, {}, RefusalReason.ITEM_TOO_LARGE, ("ALPHA-101",)),
        (91824, {"number_of_input_tokens": 60}, RefusalReason.INVALID_CONFIGURATION, ()),
    ],
    ids=["selection_too_large", "item_too_large", "budget_misconfigured"],
)
def test_a_selection_too_large_for_the_model_is_refused_in_every_language(
    locale: str, window: int, config: dict[str, Any], reason: RefusalReason, values: tuple[str, ...]
):
    reply = _Outcomes(locale).answer_prompt(window, **config)

    assert isinstance(reply, JiraErrorReply)
    assert reply.reason == reason
    _translated(reply, locale, _Outcomes("en").answer_prompt(window, **config), *values)
