from swiss_ai_hub.core.generative_ai import LLMConfig, LLMParameter
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.jira import JiraConnectionConfig

from swiss_ai_hub.agent.agents.jira_agent import JiraAgentConfig

QUERY_INSTRUCTIONS = """Select the tickets the user's question is about.
- A release or version is a fix version: fixVersion = "2.0". To compare versions, select the tickets of all of them: \
fixVersion in ("2.0", "3.0").
- Use the issue types, statuses, labels and components the user mentions. "Open" means statusCategory != Done.
- When the request refers to an earlier one ("only the bugs"), keep what the earlier request selected and narrow it.
- When the user's message contains JQL, use it as it is."""

RESPONSE_INSTRUCTIONS = """Answer the user's question from the tickets, in the language of the user's message.
- Use only what the tickets say. When they do not answer the question, say so.
- Refer to a ticket by its key, as a markdown link to its URL.
- When the question compares versions or groups of tickets, answer with a table, one row per difference.
- Keep the answer short: a sentence for a count, a list or a table for several tickets."""


def build() -> JiraAgentConfig:
    """Answers questions about tickets, such as what changed in a release or how two releases differ. The Jira
    connection and the projects are left empty on purpose: see `templates/__init__.py`."""
    return JiraAgentConfig(
        agent_id="ticket-questions",
        name=LocaleString(
            en="Ticket Questions",
            de="Fragen zu Tickets",
            fr="Questions sur les tickets",
            it="Domande sui ticket",
        ),
        description=LocaleString(
            en="Answers questions about Jira tickets, such as what changed in a release or how two releases differ. "
            "Send one complete question per call: each call starts a new conversation. It does not read comments, "
            "attachments, the history, the reporter or the assignee.",
            de="Beantwortet Fragen zu Jira-Tickets, etwa was sich in einer Version geändert hat oder worin sich zwei "
            "Versionen unterscheiden. Senden Sie pro Aufruf eine vollständige Frage: Jeder Aufruf beginnt ein neues "
            "Gespräch. Kommentare, Anhänge, Änderungsverlauf, Autor und Bearbeiter werden nicht gelesen.",
            fr="Répond aux questions sur des tickets Jira, par exemple ce qui a changé dans une version ou en quoi "
            "deux versions diffèrent. Envoyez une question complète par appel : chaque appel ouvre une nouvelle "
            "conversation. Il ne lit ni les commentaires, ni les pièces jointes, ni l'historique, ni le rapporteur, "
            "ni le responsable.",
            it="Risponde a domande sui ticket Jira, ad esempio che cosa è cambiato in una versione o in che cosa "
            "differiscono due versioni. Inviate una domanda completa per chiamata: ogni chiamata apre una nuova "
            "conversazione. Non legge commenti, allegati, cronologia, autore né assegnatario.",
        ),
        icon="mdi:jira",
        llm=LLMConfig(
            model_name="text-generation/gemma-4-31B-it",
            default_parameter=LLMParameter(temperature=0.2, timeout=300.0),
        ),
        jira=JiraConnectionConfig(),
        project_keys=None,
        query_instructions=QUERY_INSTRUCTIONS,
        response_instructions=RESPONSE_INSTRUCTIONS,
    )
