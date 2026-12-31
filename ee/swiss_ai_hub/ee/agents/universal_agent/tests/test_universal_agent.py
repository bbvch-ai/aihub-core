"""The Universal Agent hands its instructed history to the conversation, lets the model work through every tool it
offers, and completes with the reply; nothing is loaded into the prompt up front."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.agent.capabilities import HereAndNow, ToolLoop, ToolLoopConfig, WebFetchConfig, WebSearchConfig
from swiss_ai_hub.core.events.agent import (
    CompleteConversationEvent,
    ConversationContextualizedEvent,
    KnowledgeReference,
    LLMEvent,
    Message,
    ToolLoopFinishedEvent,
    UserMessageEvent,
    UserUploadedFile,
)
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.testing.auth_utils import fake_user

from swiss_ai_hub.ee.agents.universal_agent.universal_agent import UniversalAgent
from swiss_ai_hub.ee.agents.universal_agent.universal_agent_config import UniversalAgentConfig
from swiss_ai_hub.ee.i18n.enterprise_locale_handler import EnterpriseLocaleHandler

T = EnterpriseLocaleHandler("en")
REPORT = UserUploadedFile(
    filename="report.pdf", file_type="application/pdf", file_id="11111111-1111-4111-8111-111111111111"
)
POLICIES = KnowledgeReference(database="hr", namespace="policies")


def _config(**fields: object) -> UniversalAgentConfig:
    return UniversalAgentConfig(
        agent_id="universal-test",
        name=LocaleString(en="Universal"),
        description=LocaleString(en="Universal fixture"),
        llm=LLMConfig(model_name="text-generation/dummy"),
        **fields,
    )


def _message(*messages: ChatMessage) -> UserMessageEvent:
    return UserMessageEvent(
        messages=list(messages), user=fake_user(), locale="en", files=[REPORT], knowledge_references=[POLICIES]
    )


def test_the_blueprint_offers_knowledge_files_memory_web_pages_web_search_the_sandbox_and_other_agents_in_one_loop():
    UniversalAgent.validate_workflow(UniversalAgentConfig)

    assert {capability.__name__ for capability in UniversalAgent.installed_capabilities()} == {
        "Conversation",
        "ToolLoop",
        "Knowledge",
        "AttachedFiles",
        "Memory",
        "WebFetch",
        "WebSearch",
        "RecordExtraction",
        "AgentTools",
    }
    assert UniversalAgent.tools.names() == [
        "search_knowledge",
        "read_attached_files",
        "recall_memory",
        "fetch_web_pages",
        "search_web",
        "extract_records",
        "ask_agent",
        "run_command",
        "get_process_status",
        "send_process_input",
        "kill_process",
        "list_processes",
        "list_files",
        "read_file",
        "write_file",
        "replace_file_content",
        "grep_search",
        "glob_search",
        "display_file",
        "list_my_files",
        "read_my_file",
        "list_knowledge_documents",
        "search_knowledge_content",
        "read_knowledge_document",
        "rank_knowledge_documents",
        "copy_knowledge_documents",
        "select_knowledge_documents",
        "aggregate_extracted_table",
        "read_extracted_table_rows",
    ]


@pytest.mark.asyncio
async def test_the_agents_instructions_lead_one_system_message_ahead_of_the_clients():
    event = _message(
        ChatMessage(role=MessageRole.SYSTEM, content="Client prompt."),
        ChatMessage(role=MessageRole.USER, content="Hi"),
    )

    request = await UniversalAgent().contextualize_step(
        event, agent_config=_config(instructions=LocaleString(en="Answer briefly.")), t=T
    )

    head = request.history[0]
    assert [message.role for message in request.history] == [MessageRole.SYSTEM, MessageRole.USER]
    assert head.content.startswith(T("agent.universal_agent.prompt.instructions"))
    assert head.content.index("Answer briefly.") < head.content.index("Client prompt.")


@pytest.mark.asyncio
@pytest.mark.parametrize("web_search", [None, WebSearchConfig()])
async def test_the_agent_knows_today_and_its_country_with_and_without_web_search(web_search: WebSearchConfig | None):
    """They stand before the profile's instructions, so a profile for people elsewhere can overrule them."""
    event = _message(ChatMessage(role=MessageRole.USER, content="Welches Datum ist heute?"))
    config = _config(instructions=LocaleString(en="Our users are in Austria."), web_search=web_search)

    request = await UniversalAgent().contextualize_step(event, agent_config=config, t=T)

    head = request.history[0].content
    here_and_now = HereAndNow.current().instructions(T)
    assert here_and_now in head
    assert head.index(here_and_now) < head.index("Our users are in Austria.")


@pytest.mark.asyncio
async def test_with_agent_tools_on_the_section_covers_own_and_agent_lists_and_the_field_rule():
    """A follow-up such as "only the bugs" was answered from the agent's earlier list by wording ("Fixed …"), which
    shows no issue type, and "not available" was passed on as "there are none"."""
    from swiss_ai_hub.agent.capabilities import AgentToolsConfig

    event = _message(ChatMessage(role=MessageRole.USER, content="Only the bugs"))

    request = await UniversalAgent().contextualize_step(
        event, agent_config=_config(agent_tools=AgentToolsConfig()), t=T
    )

    head = request.history[0].content
    section = T("agent.universal_agent.prompt.agent_answers")
    assert section in head
    assert "yours or an agent's" in section
    assert "ask the agent that holds those items again with the narrower request" in section
    assert "as a field such as 'Type: Bug'; wording such as 'Fixed …' does not show it" in section
    assert "say it is not available, never that there is none" in section
    assert head.index(T("agent.universal_agent.prompt.instructions")) < head.index(section)


@pytest.mark.asyncio
async def test_without_agent_tools_the_section_is_left_out():
    event = _message(ChatMessage(role=MessageRole.USER, content="Only the bugs"))

    request = await UniversalAgent().contextualize_step(event, agent_config=_config(), t=T)

    assert "ask the agent that holds those items again" not in request.history[0].content


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", ["en", "de", "fr", "it"])
async def test_every_profile_gets_the_partial_search_result_line(locale: str):
    """A search hit holding part of a ticket's discussion was presented as all of it, and its author guessed."""
    t = EnterpriseLocaleHandler(locale)
    event = _message(ChatMessage(role=MessageRole.USER, content="Hi"))

    request = await UniversalAgent().contextualize_step(event, agent_config=_config(), t=t)

    instructions = t("agent.universal_agent.prompt.instructions")
    assert instructions in request.history[0].content
    line = {
        "en": "- A search result can hold only part of a document or its discussion: never present what it shows as "
        "all there is, and name who wrote something as the source writes it.",
        "de": "- Ein Suchergebnis kann nur einen Teil eines Dokuments oder seiner Diskussion enthalten",
        "fr": "- Un résultat de recherche peut ne contenir qu'une partie d'un document ou de sa discussion",
        "it": "- Un risultato di ricerca può contenere solo una parte di un documento o della sua discussione",
    }[locale]
    assert line in instructions
    assert t("agent.universal_agent.prompt.agent_answers") != "agent.universal_agent.prompt.agent_answers"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "definition", "none_fits", "same_kind", "reason"),
    [
        (
            "en",
            "passages that define its terms",
            "stays unclassified",
            "both before or both after discount",
            "the reason is not known",
        ),
        (
            "de",
            "die ihre Begriffe definieren",
            "bleibt nicht zugeordnet",
            "beide vor oder beide nach Rabatt",
            "der Grund nicht bekannt ist",
        ),
        (
            "fr",
            "qui définissent ses termes",
            "reste non classée",
            "tous deux avant ou tous deux après remise",
            "la raison n'est pas connue",
        ),
        (
            "it",
            "che ne definiscono i termini",
            "resta non classificata",
            "entrambi prima o entrambi dopo lo sconto",
            "il motivo non è noto",
        ),
    ],
)
async def test_every_profile_is_told_to_compare_only_amounts_of_the_same_kind(
    locale: str, definition: str, none_fits: str, same_kind: str, reason: str
):
    """Overviews before discount were compared with invoice amounts after it, and the constant 13 % between them was
    explained with services nobody had billed; subscriptions were taken for orders without reading the definition."""
    event = _message(ChatMessage(role=MessageRole.USER, content="Hi"))

    request = await UniversalAgent().contextualize_step(
        event, agent_config=_config(), t=EnterpriseLocaleHandler(locale)
    )

    head = request.history[0].content
    assert all(text in head for text in (definition, none_fits, same_kind, reason))


@pytest.mark.asyncio
async def test_the_pages_referenced_with_hash_are_named_in_the_instructions():
    """A `#` link is not in the message text, only in the tool's description; without this a model asked to
    summarise "this page" answered that it saw no link."""
    event = _message(ChatMessage(role=MessageRole.USER, content="Please summarize this page"))
    event.web_references = ["https://github.com"]

    request = await UniversalAgent().contextualize_step(event, agent_config=_config(web_fetch=WebFetchConfig()), t=T)

    head = request.history[0].content
    assert "- https://github.com" in head
    assert "fetch_web_pages" in head


@pytest.mark.asyncio
async def test_with_web_fetch_off_the_linked_pages_are_named_as_unreadable():
    """Without the note a model handed a bare URL summarised the page it imagined from it."""
    event = _message(ChatMessage(role=MessageRole.USER, content="Summarize https://example.com/a"))
    event.web_references = ["https://github.com"]

    request = await UniversalAgent().contextualize_step(event, agent_config=_config(), t=T)

    head = request.history[0].content
    assert "- https://example.com/a\n- https://github.com" in head
    assert "cannot open links" in head
    assert "fetch_web_pages" not in head


@pytest.mark.asyncio
async def test_with_web_fetch_off_a_message_without_links_gets_no_note():
    event = _message(ChatMessage(role=MessageRole.USER, content="Hi"))

    request = await UniversalAgent().contextualize_step(event, agent_config=_config(), t=T)

    assert "cannot open links" not in request.history[0].content


@pytest.mark.asyncio
async def test_the_loop_gets_the_messages_files_and_references():
    event = _message(ChatMessage(role=MessageRole.USER, content="Summarise the report and https://example.com/a"))
    event.web_references = ["https://example.com/b"]
    ctx = ConversationContextualizedEvent(history=event.messages, query="Summarise the report")

    request = await UniversalAgent().loop_step(ctx, event)

    assert (request.loop, request.files, request.knowledge_references) == ("tools", [REPORT], [POLICIES])
    assert request.web_references == ["https://example.com/a", "https://example.com/b"]


@pytest.mark.asyncio
async def test_the_reply_completes_the_turn():
    answer = LLMEvent(
        input_messages=[],
        output_messages=[Message.from_string(role="assistant", content="Done.")],
        chat_model_name="text-generation/dummy",
    )
    ctx = ConversationContextualizedEvent(history=[], query="Summarise the report")

    events = await UniversalAgent().complete_step(
        ToolLoopFinishedEvent(answer=answer),
        ctx,
        agent_config=_config(),
        run_context=AsyncMock(get=AsyncMock(return_value=None)),
        displayer=MagicMock(),
        topic=MagicMock(),
        t=T,
        user=None,
    )

    assert [type(event) for event in events] == [CompleteConversationEvent]


@pytest.mark.asyncio
async def test_a_reply_without_text_is_asked_for_once_more_before_it_completes_the_turn(
    monkeypatch: pytest.MonkeyPatch,
):
    """Right after attaching its result files Kimi K2.6 now and then ended the turn with nothing: the user got the
    files and no answer, and the run counted as successful."""
    empty = LLMEvent(input_messages=[], output_messages=[], chat_model_name="text-generation/dummy")
    written = [Message.from_string(role="assistant", content="All three months match.")]
    monkeypatch.setattr(
        ToolLoop, "ask_again", AsyncMock(return_value=empty.model_copy(update={"output_messages": written}))
    )

    events = await UniversalAgent().complete_step(
        ToolLoopFinishedEvent(answer=empty),
        ConversationContextualizedEvent(history=[], query="Do they match?"),
        agent_config=_config(),
        run_context=AsyncMock(get=AsyncMock(return_value=None)),
        displayer=MagicMock(),
        topic=MagicMock(),
        t=T,
        user=None,
    )

    assert events[-1].answer.output_messages[-1].content == "All three months match."


DOCUMENT_TOOLS = {
    "list_knowledge_documents",
    "search_knowledge_content",
    "read_knowledge_document",
    "select_knowledge_documents",
    "copy_knowledge_documents",
}


def _tool_context(config: UniversalAgentConfig):
    from swiss_ai_hub.agent.capabilities import ToolContext
    from swiss_ai_hub.core.displayers import EventDisplayer

    return ToolContext(agent_config=config, displayer=MagicMock(spec=EventDisplayer), t=T)


def test_a_profile_saved_before_the_document_tools_is_offered_none_of_them():
    """The document tools and the extraction stay off until a profile switches them on."""
    from swiss_ai_hub.agent.capabilities import RecordExtraction

    context = _tool_context(_config())

    assert not DOCUMENT_TOOLS & set(UniversalAgent.tools.function_tools(context, ToolLoopConfig()))
    assert RecordExtraction.tool_definition(context) is None


def test_a_profile_with_the_document_tools_on_offers_them():
    from swiss_ai_hub.agent.capabilities import KnowledgeDocumentConfig

    context = _tool_context(_config(knowledge_documents=KnowledgeDocumentConfig(enabled=True)))

    assert DOCUMENT_TOOLS <= set(UniversalAgent.tools.function_tools(context, ToolLoopConfig()))


def test_ranking_by_meaning_comes_with_the_document_tools_without_a_setting():
    from swiss_ai_hub.agent.capabilities import KnowledgeDocumentConfig

    form = UniversalAgentConfig.as_form()
    context = _tool_context(_config(knowledge_documents=KnowledgeDocumentConfig(enabled=True)))

    assert "semantic_search" not in KnowledgeDocumentConfig.model_fields
    assert form.knowledge_documents.discovery is False
    assert "rank_knowledge_documents" in UniversalAgent.tools.function_tools(context, ToolLoopConfig())


@pytest.mark.parametrize("locale", ["en", "de", "fr", "it"])
@pytest.mark.asyncio
async def test_with_the_document_tools_on_a_period_is_passed_as_days_and_never_as_a_folder(locale: str):
    """Asked for "the invoices of 2025", the model listed a year folder, since the text named "a year" next to "a
    folder", and missed every invoice without a date in its path."""
    from swiss_ai_hub.agent.capabilities import KnowledgeDocumentConfig

    t = EnterpriseLocaleHandler(locale)
    event = _message(ChatMessage(role=MessageRole.USER, content="List the invoices of 2025"))
    section = t("agent.universal_agent.prompt.document_search")

    without = await UniversalAgent().contextualize_step(event, agent_config=_config(), t=t)
    request = await UniversalAgent().contextualize_step(
        event, agent_config=_config(knowledge_documents=KnowledgeDocumentConfig(enabled=True)), t=t
    )

    assert section in request.history[0].content
    assert section not in without.history[0].content
    assert "period_start" in section
    assert "period_end" in section
    assert "document_types" in section
    assert "attribute_conditions" in section
    assert "unknown" in section
    if locale == "en":
        assert "(a supplier, a number, a folder)" in section
        assert "never a year folder the user did not write" in section


@pytest.mark.parametrize("locale", ["en", "de", "fr", "it"])
def test_a_calculation_over_a_spreadsheet_is_sent_to_the_sandbox_and_not_to_the_extraction(locale: str):
    """Told only that totals need the extraction, the model never worked on the stored workbook itself."""
    section = EnterpriseLocaleHandler(locale)("agent.universal_agent.prompt.document_search")

    assert "copy_knowledge_documents" in section
    assert "content='text'" in section
    assert section.index("extract_records") < section.index("copy_knowledge_documents")


@pytest.mark.asyncio
async def test_an_earlier_table_reaches_the_loop_as_one_line():
    from swiss_ai_hub.core.generative_ai import ExtractedTableMarkup

    earlier = f"{ExtractedTableMarkup.wrap('| a |', rows=4)}\n\nSummary"
    event = _message(
        ChatMessage(role=MessageRole.USER, content="first"),
        ChatMessage(role=MessageRole.ASSISTANT, content=earlier),
        ChatMessage(role=MessageRole.USER, content="next"),
    )

    request = await UniversalAgent().contextualize_step(event, agent_config=_config(), t=T)

    assert request.history[2].content == "[A table of 4 extracted rows was shown here.]\n\nSummary"


def test_asking_other_agents_is_a_setting_that_starts_off():
    """A profile saved before the setting existed, and a new one left alone, asks no other agent."""
    from swiss_ai_hub.core.form import Group

    groups = {element.name: element for element in UniversalAgentConfig.as_form().to_formkit_form()}

    assert _config().agent_tools is None
    assert isinstance(groups["agent_tools"], Group)
    assert groups["agent_tools"].nullable is True
    assert groups["agent_tools"].default_enabled is False


def test_a_profile_naming_its_agents_and_their_approval_is_stored_and_submitted_as_such():
    from swiss_ai_hub.agent.capabilities import AgentToolChoice, AgentToolsConfig
    from swiss_ai_hub.core.agents import AgentRef

    law = AgentRef(agent_class="RAGAgent", agent_id="law")
    config = _config(
        agent_tools=AgentToolsConfig(
            only_listed=True, agents=[AgentToolChoice(agent=law, approval="every_call")], timeout_seconds=60
        )
    )
    schema = UniversalAgentConfig.as_form().to_configurable_submission_model().model_json_schema()

    stored = UniversalAgentConfig.model_validate(config.model_dump(mode="json"))
    assert stored.agent_tools.admits("RAGAgent", "law")
    assert not stored.agent_tools.admits("RAGAgent", "hr")
    assert stored.agent_tools.approval_for("RAGAgent", "law") == "every_call"
    assert "agent_tools" in schema["properties"]


def test_the_setting_offers_an_agent_picker_per_row_and_every_approval_policy():
    from swiss_ai_hub.agent.capabilities import ToolApprovalPolicy
    from swiss_ai_hub.core.form import AgentSelector, Select

    group = {element.name: element for element in UniversalAgentConfig.as_form().to_formkit_form()}["agent_tools"]
    elements = {element.name: element for element in group.children}
    row = {element.name: element for element in elements["agents"].children}
    policies = [policy.value for policy in ToolApprovalPolicy]

    assert elements["agents"].label == "Agents to Ask"
    assert isinstance(row["agent"], AgentSelector)
    assert [option["value"] for option in row["approval"].options] == policies
    assert isinstance(elements["default_approval"], Select)
    assert [option["value"] for option in elements["default_approval"].options] == policies


def test_how_long_a_chain_of_agents_may_grow_is_not_the_profile_s_to_raise():
    form = UniversalAgentConfig.as_form()
    group = {element.name: element for element in form.to_formkit_form()}["agent_tools"]
    schema = form.to_configurable_submission_model().model_json_schema()

    assert "max_depth" not in {element.name for element in group.children}
    assert "max_depth" not in str(schema)
