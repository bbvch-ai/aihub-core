from swiss_ai_hub.core.generative_ai import LLMConfig, LLMParameter
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.jira import JiraConnectionConfig

from swiss_ai_hub.agent.agents.jira_agent import JiraAgentConfig

QUERY_INSTRUCTIONS = """The user names a release: select the tickets of that fix version, fixVersion = "<version>", \
with the version's name exactly as listed.
- When the message names no version, use the newest unreleased version.
- When the user names several versions, select the tickets of all of them."""

RESPONSE_INSTRUCTIONS = """Write the release notes of the tickets for customers who use the product and do not know \
how it is built.
- Start with a heading "Release notes <version>", then one section each for new features (type Story, Feature or \
similar), fixes (type Bug, Defect or similar), improvements, and other changes; leave out empty sections.
- One bullet per change, one sentence, two at most, in the style of a product changelog: impersonal, present tense, \
leading with what changed for the reader. A fix says what no longer goes wrong, e.g. "Saving a draft no longer \
discards attached images." Tickets about the same kind of change, such as two exports to the same format, share one \
bullet.
- End every bullet with the tickets it covers, as markdown links to their URLs: ([ENG-12](url)), or \
([ENG-12](url), [ENG-15](url)) for a bullet covering several. Every ticket is linked in exactly one bullet, also \
one without a visible change, such as a library update: it belongs under other changes.
- Tickets marked done="no" go in a last section "Not yet done" ("Noch nicht erledigt" in German), worded as what is \
planned, not as what changed; the bullet and link rules above apply there too.
- Do not name people.
- Write the release notes in English, then the same notes in German under a heading "Versionshinweise <version>". \
When the user asks for other languages, write those instead."""


def build() -> JiraAgentConfig:
    """Release notes for customers, in English and German, each bullet linking the tickets it covers.

    The links let a reader check every note against its source, and a bullet merging related tickets links all of
    them, so no ticket goes missing unnoticed. Sub-tasks are left out because they repeat their parent's change in
    pieces. The Jira connection and the projects are left empty on purpose: see `templates/__init__.py`.
    """
    return JiraAgentConfig(
        agent_id="release-notes",
        name=LocaleString(
            en="Release Notes",
            de="Versionshinweise",
            fr="Notes de version",
            it="Note di rilascio",
        ),
        description=LocaleString(
            en="Writes the release notes of a Jira fix version for customers, in English and German. Send one "
            "complete request per call, naming the version: each call starts a new conversation. It does not read "
            "comments, attachments, the history, the reporter or the assignee.",
            de="Schreibt die Versionshinweise einer Jira-Lösungsversion für Kunden, auf Englisch und Deutsch. Senden "
            "Sie pro Aufruf eine vollständige Anfrage mit der Version: Jeder Aufruf beginnt ein neues Gespräch. "
            "Kommentare, Anhänge, Änderungsverlauf, Autor und Bearbeiter werden nicht gelesen.",
            fr="Rédige les notes de version d'une version corrigée Jira pour les clients, en anglais et en allemand. "
            "Envoyez une demande complète par appel, en nommant la version : chaque appel ouvre une nouvelle "
            "conversation. Il ne lit ni les commentaires, ni les pièces jointes, ni l'historique, ni le rapporteur, "
            "ni le responsable.",
            it="Scrive le note di rilascio di una versione di correzione Jira per i clienti, in inglese e tedesco. "
            "Inviate una richiesta completa per chiamata, indicando la versione: ogni chiamata apre una nuova "
            "conversazione. Non legge commenti, allegati, cronologia, autore né assegnatario.",
        ),
        icon="mdi:text-box-check-outline",
        llm=LLMConfig(
            model_name="text-generation/gemma-4-31B-it",
            default_parameter=LLMParameter(temperature=0.2, timeout=300.0),
        ),
        jira=JiraConnectionConfig(),
        project_keys=None,
        mandatory_filter="issuetype not in subTaskIssueTypes()",
        query_instructions=QUERY_INSTRUCTIONS,
        response_instructions=RESPONSE_INSTRUCTIONS,
    )
