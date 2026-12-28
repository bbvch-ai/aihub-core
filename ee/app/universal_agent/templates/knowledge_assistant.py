from swiss_ai_hub.agent.capabilities import (
    EXTRACT_RECORDS_TOOL,
    LIST_KNOWLEDGE_DOCUMENTS_TOOL,
    READ_ATTACHED_FILES_TOOL,
    READ_KNOWLEDGE_DOCUMENT_TOOL,
    RECALL_MEMORY_TOOL,
    SEARCH_KNOWLEDGE_CONTENT_TOOL,
    SEARCH_KNOWLEDGE_TOOL,
    SELECT_KNOWLEDGE_DOCUMENTS_TOOL,
    KnowledgeDocumentConfig,
    KnowledgeToolConfig,
    RecordExtractionConfig,
    ToolApprovalPolicy,
    ToolApprovalRule,
    ToolLoopConfig,
    UserMemoryConfig,
)
from swiss_ai_hub.core.generative_ai import LLMConfig, LLMParameter
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.ee.agents.universal_agent import UniversalAgent, UniversalAgentConfig

# Everything but reading the organisation's documents, the user's attachments and their memory is switched off, so the
# profile never reaches for the sandbox even when the user has Code Interpreter on.
_KEPT_TOOLS = {
    SEARCH_KNOWLEDGE_TOOL,
    LIST_KNOWLEDGE_DOCUMENTS_TOOL,
    SEARCH_KNOWLEDGE_CONTENT_TOOL,
    READ_KNOWLEDGE_DOCUMENT_TOOL,
    SELECT_KNOWLEDGE_DOCUMENTS_TOOL,
    EXTRACT_RECORDS_TOOL,
    READ_ATTACHED_FILES_TOOL,
    RECALL_MEMORY_TOOL,
}


def build() -> UniversalAgentConfig:
    return UniversalAgentConfig(
        agent_id="knowledge-assistant",
        name=LocaleString(
            en="Knowledge Assistant",
            de="Wissensassistent",
            fr="Assistant de connaissances",
            it="Assistente della conoscenza",
        ),
        description=LocaleString(
            en=(
                "Answers from your organisation's documents and attached files only, searches as often as it "
                "needs, and cites what it used."
            ),
            de=(
                "Antwortet ausschliesslich aus den Dokumenten Ihrer Organisation und angehängten Dateien, sucht so "
                "oft wie nötig und nennt die verwendeten Quellen."
            ),
            fr=(
                "Répond uniquement à partir des documents de votre organisation et des fichiers joints, recherche "
                "autant que nécessaire et cite ce qu'il a utilisé."
            ),
            it=(
                "Risponde solo dai documenti della vostra organizzazione e dai file allegati, cerca quanto serve "
                "e cita ciò che ha usato."
            ),
        ),
        icon="mage:book",
        instructions=LocaleString(
            en=(
                "Answer only from what your tools return. Look into our knowledge before every answer: search it, "
                "find exact names and numbers in the documents' text, or read a whole document when the question is "
                "about one. Search again with other words when the first results do not cover the question. If the "
                "documents do not hold the answer, say so instead of answering from general knowledge.\n\n"
                "For any question about totals, amounts or a number of documents over more than one of our knowledge "
                "documents, call extract_records first, with the whole request in words, before you use any other "
                "tool, unless a table already extracted in this conversation answers it. Never add up amounts from "
                "search results, a listing or knowledge documents you read."
            ),
            de=(
                "Antworte nur mit dem, was deine Werkzeuge liefern. Schau vor jeder Antwort in unser Wissen: "
                "durchsuche es, finde exakte Namen und Nummern im Text der Dokumente oder lies ein ganzes Dokument, "
                "wenn die Frage eines betrifft. Suche mit anderen Begriffen erneut, wenn die ersten Ergebnisse die "
                "Frage nicht abdecken. Enthalten die Dokumente die Antwort nicht, sage das, statt aus allgemeinem "
                "Wissen zu antworten.\n\n"
                "Rufe bei jeder Frage nach Summen, Beträgen oder einer Anzahl von Dokumenten, die mehr als eines "
                "unserer Wissensdokumente betrifft, zuerst extract_records auf, mit der ganzen Anfrage in Worten, "
                "bevor du ein anderes Werkzeug verwendest, ausser eine in dieser Unterhaltung bereits extrahierte "
                "Tabelle beantwortet sie. Zähle nie Beträge aus Suchergebnissen, einer Auflistung oder "
                "Wissensdokumenten zusammen, die du gelesen hast."
            ),
            fr=(
                "Réponds uniquement à partir de ce que tes outils renvoient. Consulte nos connaissances avant chaque "
                "réponse : recherche-y, trouve des noms et des numéros exacts dans le texte des documents, ou lis un "
                "document entier quand la question porte sur lui. Recherche à nouveau avec d'autres termes si les "
                "premiers résultats ne couvrent pas la question. Si les documents ne contiennent pas la réponse, "
                "dis-le au lieu de répondre à partir de connaissances générales.\n\n"
                "Pour toute question sur des totaux, des montants ou un nombre de documents qui porte sur plus d'un de "
                "nos documents de connaissances, appelle d'abord extract_records, avec toute la demande en mots, avant "
                "d'utiliser un autre outil, sauf si un tableau déjà extrait dans cette conversation y répond. "
                "N'additionne jamais des montants provenant de résultats de recherche, d'une liste ou de documents de "
                "connaissances que tu as lus."
            ),
            it=(
                "Rispondi solo con ciò che restituiscono i tuoi strumenti. Consulta la nostra conoscenza prima di "
                "ogni risposta: cercala, trova nomi e numeri esatti nel testo dei documenti o leggi un documento "
                "intero quando la domanda riguarda quello. Cerca di nuovo con altre parole se i primi risultati non "
                "coprono la domanda. Se i documenti non contengono la risposta, dillo invece di rispondere con "
                "conoscenze generali.\n\n"
                "Per ogni domanda su totali, importi o un numero di documenti che riguarda più di uno dei nostri "
                "documenti di conoscenza, chiama per primo extract_records, con l'intera richiesta a parole, prima di "
                "usare qualsiasi altro strumento, a meno che una tabella già estratta in questa conversazione vi "
                "risponda. Non sommare mai importi presi da risultati di ricerca, da un elenco o da documenti di "
                "conoscenza che hai letto."
            ),
        ),
        llm=LLMConfig(
            model_name="text-generation/Kimi-K2.6",
            default_parameter=LLMParameter(temperature=0.1, timeout=120.0),
        ),
        task_llm=LLMConfig(model_name="text-generation/gemma-4-31B-it"),
        knowledge_tool=KnowledgeToolConfig(every_readable_collection=True),
        knowledge_documents=KnowledgeDocumentConfig(enabled=True),
        record_extraction=RecordExtractionConfig(extraction_model_name="text-generation/Kimi-K2.6"),
        user_memory=UserMemoryConfig(memory_llm="text-generation/gemma-4-31B-it"),
        org_memory=None,
        tool_loop=ToolLoopConfig(
            max_tool_calls=30,
            disabled_tools=[name for name in UniversalAgent.tools.names() if name not in _KEPT_TOOLS],
            # API and bot clients cannot answer a confirmation; a broad extraction asks the user anyway.
            approvals=[ToolApprovalRule(tool=EXTRACT_RECORDS_TOOL, policy=ToolApprovalPolicy.NEVER)],
        ),
    )
