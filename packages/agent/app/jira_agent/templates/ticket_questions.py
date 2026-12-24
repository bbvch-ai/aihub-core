from swiss_ai_hub.core.generative_ai import LLMConfig, LLMParameter
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.jira import JiraConnectionConfig

from swiss_ai_hub.agent.agents.jira_agent import JiraAgentConfig, JiraAnswerMode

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
            en="Answers questions about Jira tickets: finds and counts them, reads single tickets with their "
            "comments, change history and pictures, and knows the dates of releases, the progress of epics "
            "and the order of the backlog. Send one complete question per call: each call starts a new "
            "conversation. It cannot tell who the user is in Jira, so name the person for questions such as "
            '"my tickets". It does not read work logs or the content of attached files.',
            de="Beantwortet Fragen zu Jira-Tickets: sucht und zählt sie, liest einzelne Tickets mit Kommentaren,"
            " Änderungsverlauf und Bildern und kennt die Termine der Versionen, den Fortschritt der Epics und"
            " die Reihenfolge des Backlogs. Senden Sie pro Aufruf eine vollständige Frage: Jeder Aufruf "
            "beginnt ein neues Gespräch. Der Assistent weiss nicht, wer Sie in Jira sind; nennen Sie bei "
            "Fragen wie «meine Tickets» die Person. Arbeitsprotokolle und der Inhalt angehängter Dateien "
            "werden nicht gelesen.",
            fr="Répond aux questions sur des tickets Jira : les cherche et les compte, lit des tickets avec "
            "leurs commentaires, leur historique et leurs images, et connaît les dates des versions, "
            "l'avancement des epics et l'ordre du backlog. Envoyez une question complète par appel : chaque "
            "appel ouvre une nouvelle conversation. Il ne sait pas qui est l'utilisateur dans Jira ; nommez "
            "donc la personne pour des questions comme « mes tickets ». Il ne lit ni les journaux de travail "
            "ni le contenu des pièces jointes.",
            it="Risponde a domande sui ticket Jira: li cerca e li conta, legge singoli ticket con commenti, "
            "cronologia e immagini, e conosce le date delle versioni, l'avanzamento delle epic e l'ordine del"
            " backlog. Inviate una domanda completa per chiamata: ogni chiamata apre una nuova conversazione."
            " Non sa chi è l'utente in Jira, quindi per domande come «i miei ticket» indicate la persona. Non"
            " legge i registri di lavoro né il contenuto dei file allegati.",
        ),
        icon="mdi:jira",
        llm=LLMConfig(
            model_name="text-generation/gemma-4-31B-it",
            default_parameter=LLMParameter(temperature=0.2, timeout=300.0),
        ),
        jira=JiraConnectionConfig(),
        project_keys=None,
        answer_mode=JiraAnswerMode.STEP_BY_STEP,
        query_instructions=QUERY_INSTRUCTIONS,
        response_instructions=RESPONSE_INSTRUCTIONS,
    )
