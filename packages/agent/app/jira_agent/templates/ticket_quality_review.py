from swiss_ai_hub.core.generative_ai import LLMConfig, LLMParameter
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.jira import JiraConnectionConfig

from swiss_ai_hub.agent.agents.jira_agent import JiraAgentConfig

QUERY_INSTRUCTIONS = """Select the tickets the user wants reviewed: by key (key in (ENG-1, ENG-2)), by fix version, \
status, label or component.
- When the request names a version, select all its tickets: write only fixVersion = "<version>", also when it asks \
for tickets without acceptance criteria. Add no condition on the status unless the request says "open" or "not done": \
the review covers the done tickets too.
- When the request names no restriction, select the open tickets. "Open" means statusCategory != Done.
- The query only selects the tickets to review: never filter on what the review judges, such as a missing description \
or acceptance criteria, and never search the tickets' text for it."""

RESPONSE_INSTRUCTIONS = """Review the quality of each ticket, in the language of the user's message, as a team lead \
preparing a sprint would.
- A ticket is good when its summary says what it is about, its description says why it is needed, and it has \
acceptance criteria that can be checked.
- A ticket has acceptance criteria only when its description lists them as such; a reproduction log, an analysis or \
a proposed fix does not count, however long or detailed it is.
- Also point out what contradicts itself, numbers or limits that disagree with each other, and anything a developer \
would have to ask about before starting.
- List only the tickets with problems, in a table: the ticket key as a markdown link to its URL, what is missing or \
unclear, and a concrete suggestion. Then say how many tickets were reviewed and how many are fine."""


def build() -> JiraAgentConfig:
    """Reviews tickets before they are planned: what is missing or unclear, and how to fix it. The Jira connection and
    the projects are left empty on purpose: see `templates/__init__.py`."""
    return JiraAgentConfig(
        agent_id="ticket-quality-review",
        name=LocaleString(
            en="Ticket Quality Review",
            de="Ticket-Qualitätsprüfung",
            fr="Revue de qualité des tickets",
            it="Revisione della qualità dei ticket",
        ),
        description=LocaleString(
            en="Reviews Jira tickets for what is missing or unclear before they are planned, and suggests how to fix "
            "it. Send one complete request per call, naming the tickets: each call starts a new conversation. It does "
            "not read comments, attachments, the history, the reporter or the assignee.",
            de="Prüft Jira-Tickets vor der Planung darauf, was fehlt oder unklar ist, und schlägt Verbesserungen vor. "
            "Senden Sie pro Aufruf eine vollständige Anfrage mit den Tickets: Jeder Aufruf beginnt ein neues "
            "Gespräch. Kommentare, Anhänge, Änderungsverlauf, Autor und Bearbeiter werden nicht gelesen.",
            fr="Vérifie avant leur planification ce qui manque ou n'est pas clair dans des tickets Jira, et propose "
            "comment y remédier. Envoyez une demande complète par appel, en nommant les tickets : chaque appel ouvre "
            "une nouvelle conversation. Il ne lit ni les commentaires, ni les pièces jointes, ni l'historique, ni le "
            "rapporteur, ni le responsable.",
            it="Verifica prima della pianificazione che cosa manca o non è chiaro nei ticket Jira e propone come "
            "rimediare. Inviate una richiesta completa per chiamata, indicando i ticket: ogni chiamata apre una nuova "
            "conversazione. Non legge commenti, allegati, cronologia, autore né assegnatario.",
        ),
        icon="mdi:clipboard-check-outline",
        llm=LLMConfig(
            model_name="text-generation/Kimi-K2.6",
            default_parameter=LLMParameter(temperature=0.2, timeout=300.0),
        ),
        jira=JiraConnectionConfig(),
        project_keys=None,
        query_instructions=QUERY_INSTRUCTIONS,
        response_instructions=RESPONSE_INSTRUCTIONS,
    )
