from typing import Annotated, Self

from pydantic import Field, model_validator
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.agents.knowledge_extraction_agent.profile_instruction_config import ProfileInstructionConfig
from swiss_ai_hub.agent.capabilities.knowledge.knowledge_tool_config import KnowledgeToolConfig
from swiss_ai_hub.agent.capabilities.knowledge.knowledge_tool_source import KnowledgeToolSource
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_config import KnowledgeDocumentConfig
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_fields import RecordExtractionFields
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_fields import ToolLoopFields


class KnowledgeExtractionAgentConfig(RecordExtractionFields, ToolLoopFields, AgentConfig):
    """
    Configuration for KnowledgeExtractionAgent: the collections and path glob it works on, the extraction model and
    limits, whether a model searches for the documents first, and that search loop's limits (published by the runner
    with the blueprint's tools as options).

    The profile is the hard boundary of what a request may touch: whenever a profile is loaded, the document tools are
    switched on, `#` references only pick among the configured collections, and "every readable collection" is off, so a
    profile stored without these settings, or saved with them off, behaves the same. Without `discovery`, the default
    (`knowledge_documents.discovery`), every document in that boundary is read, so the table cannot miss one for its
    wording.

    The Instruction section states what the profile is for: its instructions, the one document type it reads and its
    table's columns. Its prompt is the profile's only instructions, whether or not a type is picked; switched off, the
    profile has none. Once a type is picked, the section is applied over the fields the capabilities read
    (`knowledge_documents.document_types` with `strict_types`, `record_extraction.columns`); a profile stored before the
    section existed has none picked and keeps those fields as it stored them.
    """

    instruction: Annotated[
        ProfileInstructionConfig | None,
        Field(
            title="Instruction",
            description="What this profile reads and what its table holds. A request can narrow the condition in "
            "its instructions, never replace it. Off: each request names the document types and columns.",
        ),
    ] = ProfileInstructionConfig()

    @model_validator(mode="after")
    def force_the_profile_boundary(self) -> Self:
        """Forced on load rather than baked into `as_form()`: the dispatcher merges only top-level non-configurable
        fields, so a fixed leaf inside `knowledge_documents` never reaches a stored profile and its default would apply.
        """
        self.knowledge_tool = self.knowledge_tool.model_copy(update={"every_readable_collection": False})
        self.knowledge_documents = self.knowledge_documents.model_copy(
            update={"enabled": True, "narrow_references": True}
        )
        return self

    @model_validator(mode="after")
    def apply_the_instruction_section(self) -> Self:
        """The section over the fields the capabilities read, once it names a type; in form mode, and for a profile
        stored without a type, nothing changes."""
        section = self.instruction
        if section is None or section.kind is None:
            return self
        self.knowledge_documents = self.knowledge_documents.model_copy(
            update={"document_types": [section.kind.value], "strict_types": True}
        )
        self.record_extraction = self.record_extraction.model_copy(update={"columns": section.table_columns or ""})
        return self

    def instructions_in(self, locale: str) -> str | None:
        """The section's prompt in the locale. An instructions field stored before the section existed is never
        read: it was hidden from the form, so an admin could neither see nor change what it told the model."""
        prompt = self.instruction.prompt if self.instruction is not None else None
        return (prompt.in_locale(locale) or None) if isinstance(prompt, LocaleString) else None

    @classmethod
    def as_form(cls) -> Self:
        base = AgentConfig.as_form()
        return cls(
            agent_id=base.agent_id,
            name=base.name,
            description=base.description,
            icon=base.icon,
            knowledge_tool=KnowledgeToolConfig(sources=[KnowledgeToolSource.as_form()]),
            knowledge_documents=KnowledgeDocumentConfig(
                path_glob=KnowledgeDocumentConfig.path_glob_input(),
                discovery=KnowledgeDocumentConfig.discovery_input(),
            ),
            **cls.conversation_form_elements(),
            **cls.record_extraction_form_elements(),
            instruction=ProfileInstructionConfig.as_form(),
        )
