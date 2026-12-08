from swiss_ai_hub.agent.capabilities import (
    KnowledgeToolConfig,
    UserMemoryConfig,
    WebFetchConfig,
    WebSearchConfig,
)
from swiss_ai_hub.core.generative_ai import LLMConfig, LLMParameter
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.ee.agents.universal_agent import UniversalAgentConfig


def build() -> UniversalAgentConfig:
    """The profile every new tenant gets as its default assistant, so it is the one template the main API creates
    on its own: memories stay off, and web search and reading linked pages are on."""
    return UniversalAgentConfig(
        agent_id="general-assistant",
        name=LocaleString(
            en="General Assistant",
            de="Allgemeiner Assistent",
            fr="Assistant général",
            it="Assistente generale",
        ),
        description=LocaleString(
            en=(
                "Everyday assistant for questions, writing, web research and the files you attach. Searches the "
                "knowledge databases you have access to."
            ),
            de=(
                "Alltagsassistent für Fragen, Texte, Recherchen im Web und die Dateien, die Sie anhängen. "
                "Durchsucht die Wissensdatenbanken, auf die Sie Zugriff haben."
            ),
            fr=(
                "Assistant du quotidien pour les questions, la rédaction, les recherches sur le web et les fichiers "
                "que vous joignez. Recherche dans les bases de connaissances auxquelles vous avez accès."
            ),
            it=(
                "Assistente quotidiano per domande, testi, ricerche sul web e i file che allegate. Cerca nelle "
                "banche dati di conoscenza a cui avete accesso."
            ),
        ),
        icon="mdi:assistant",
        instructions=LocaleString(
            en=(
                "Answer in the language the user writes in. Be concise and factual, and say so when you do not know "
                "something instead of guessing. When the user attaches files, base your answer on them and name the "
                "file you used. If you have access to knowledge databases, search them."
            ),
            de=(
                "Antworten Sie in der Sprache, in der der Benutzer schreibt. Antworten Sie knapp und sachlich, und "
                "sagen Sie es, wenn Sie etwas nicht wissen, statt zu raten. Wenn der Benutzer Dateien anhängt, stützen "
                "Sie Ihre Antwort darauf und nennen Sie die verwendete Datei. Wenn Sie Zugriff auf Wissensdatenbanken "
                "haben, durchsuchen Sie sie."
            ),
            fr=(
                "Répondez dans la langue de l'utilisateur. Soyez concis et factuel, et dites-le lorsque vous ne savez "
                "pas quelque chose au lieu de deviner. Lorsque l'utilisateur joint des fichiers, fondez votre réponse "
                "sur ceux-ci et nommez le fichier utilisé. Si vous avez accès à des bases de connaissances, "
                "effectuez-y des recherches."
            ),
            it=(
                "Rispondete nella lingua in cui scrive l'utente. Siate concisi e fattuali, e ditelo quando non sapete "
                "qualcosa invece di tirare a indovinare. Quando l'utente allega file, basate la risposta su di essi e "
                "indicate il file usato. Se avete accesso a banche dati di conoscenza, effettuate ricerche in esse."
            ),
        ),
        llm=LLMConfig(
            model_name="text-generation/Kimi-K2.6",
            default_parameter=LLMParameter(temperature=0.2, timeout=120.0),
        ),
        task_llm=LLMConfig(model_name="text-generation/gemma-4-31B-it"),
        knowledge_tool=KnowledgeToolConfig(every_readable_collection=True),
        user_memory=UserMemoryConfig(
            enable_user_memory_retrieval=False,
            enable_user_memory_storage=False,
            rerank_user_memory=True,
            memory_llm="text-generation/gemma-4-31B-it",
        ),
        org_memory=None,
        web_search=WebSearchConfig(),
        web_fetch=WebFetchConfig(),
    )
