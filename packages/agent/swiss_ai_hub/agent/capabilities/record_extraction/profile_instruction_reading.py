import logging

from llama_index.core.prompts.rich import RichPromptTemplate
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.record_extraction.profile_condition import ProfileCondition

logger = logging.getLogger(__name__)

PROFILE_READING_MAX_TOKENS = 512


class ProfileInstructionReading:
    """Reads the condition in a profile's instructions in a call of its own, which never sees the chat message."""

    @staticmethod
    async def ask(
        instructions: str,
        document_types: str,
        llm_config: LLMConfig,
        displayer: EventDisplayer,
        user: UserIdentity | None,
        t: LocaleHandler,
    ) -> ProfileCondition | None:
        """The condition, empty when the instructions set none; None when the model gave no usable answer, so the
        caller can refuse the request instead of reading documents without the profile's condition."""
        prompt = RichPromptTemplate(t("agent.record_extraction.prompt.read_profile"))
        async with llm_config.cost_reporting_llm(displayer, user=user) as llm:
            deterministic = llm.model_copy(update={"temperature": 0.0, "max_tokens": PROFILE_READING_MAX_TOKENS})
            try:
                condition = await deterministic.astructured_predict(
                    ProfileCondition, prompt, instructions=instructions, document_types=document_types
                )
            except ValueError:
                logger.warning("[knowledge-extraction] the profile's instructions could not be read")
                return None
        return condition.as_stated_in(instructions)
