from typing import Annotated, get_args

from llama_index.core.tools.tool_spec.base import BaseToolSpec
from swiss_ai_hub.core.events.agent import ChatFeature, NoticeKind
from swiss_ai_hub.core.generative_ai import (
    KnowledgeDocumentCriteria,
    KnowledgeDocumentSelection,
    KnowledgeDocumentSelectionResult,
    KnowledgeDocumentSelector,
)
from swiss_ai_hub.core.infrastructure import SandboxCopies

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_copier import (
    KNOWLEDGE_FOLDER,
    KnowledgeCopyContent,
    KnowledgeDocumentCopier,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_copy_report import (
    KnowledgeDocumentCopyReport,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_fields import KnowledgeDocumentFields
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_scope import KnowledgeDocumentScope
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_tool_output import (
    KnowledgeDocumentToolOutput,
)
from swiss_ai_hub.agent.capabilities.sandbox.sandbox_workspace import SandboxWorkspace
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString

COPY_KNOWLEDGE_DOCUMENTS_TOOL = "copy_knowledge_documents"
MAX_DOCUMENTS = 50


class KnowledgeDocumentCopyTools(BaseToolSpec):
    """Lets the model work on knowledge documents with code: the original files, or their text, in this conversation's
    sandbox folder.

    Apart from `KnowledgeDocumentTools`, since it needs the code sandbox: a blueprint that reads documents without
    running code would otherwise show a Code Interpreter switch that does nothing else. It copies what those tools may
    read and nothing more, so the scope is resolved again on every call and never taken from the model's arguments.
    """

    spec_functions = [COPY_KNOWLEDGE_DOCUMENTS_TOOL]

    def __init__(self, context: ToolContext) -> None:
        self.context = context
        config = context.agent_config
        if not isinstance(config, KnowledgeDocumentFields) or not config.knowledge_documents.enabled:
            self.spec_functions = []

    @ToolOptions.of(
        label=AgentLocaleString.from_i18n_path("agent.knowledge_documents.tools.copy_knowledge_documents.label"),
        approval_summary=AgentLocaleString.from_i18n_path(
            "agent.knowledge_documents.tools.copy_knowledge_documents.approval"
        ),
        chat_feature=ChatFeature.CODE_INTERPRETER,
        list_arguments=True,
    )
    async def copy_knowledge_documents(
        self,
        document_ids: Annotated[list[str] | None, "Ids from a listing or a search; null to copy by path_glob."] = None,
        path_glob: Annotated[
            str | None, "Glob on the path in its collection, e.g. 'contracts/2025/**'; null to copy by id."
        ] = None,
        collection: Annotated[
            str | None, "Only this collection, as 'database/collection' the results list it; null for all of them."
        ] = None,
        content: Annotated[
            KnowledgeCopyContent,
            "'original' for the files as they are; 'text' for their parsed text as Markdown, to compare or search "
            "wording, e.g. of PDFs; 'both'.",
        ] = "original",
    ) -> str:
        """Copies knowledge documents into the code sandbox, in this conversation's folder under copies/knowledge/, so
        run_command can work on them. Use it to calculate over a spreadsheet of our documents (its original has every
        sheet, hidden ones too, and exact numbers), or to compare or search the wording of a whole folder with code.
        Not to read one document or answer from a passage: the reading and search tools do that. Name documents by id,
        or a folder by path_glob; at most 50 documents per call. Documents already copied are only copied again when
        they changed. The result names the paths, and what was left out: say so when the answer lacks it."""
        if not document_ids and not path_glob:
            raise ValueError("Name the documents to copy: pass document_ids, path_glob, or both.")
        if content not in (kinds := get_args(KnowledgeCopyContent.__value__)):
            raise ValueError(f"content must be one of {', '.join(kinds)}.")
        scope = await KnowledgeDocumentScope.for_tool(self.context)
        selected = await self._select(scope, document_ids or [], path_glob or None, collection or None)
        found = {document.id for document in selected.documents}
        report = KnowledgeDocumentCopyReport(
            truncated_at=MAX_DOCUMENTS if selected.truncated else None,
            missing_ids=[document_id for document_id in document_ids or [] if document_id not in found],
        )
        try:
            async with SandboxWorkspace.of(self.context).copies(self.context.run_context.redis) as copies:
                copier = KnowledgeDocumentCopier(copies, scope, report)
                for document in selected.documents:
                    await copier.copy(document, content)
        except Exception:
            await self._tell_user(report)
            raise
        await self._tell_user(report)
        return report.describe()

    @staticmethod
    async def _select(
        scope: KnowledgeDocumentRunScope, document_ids: list[str], path_glob: str | None, collection: str | None
    ) -> KnowledgeDocumentSelectionResult:
        collections = scope.pairs_in(collection)
        if collection and not collections:
            raise LookupError(KnowledgeDocumentToolOutput.unknown_collection(scope, collection))
        criteria = KnowledgeDocumentCriteria(document_ids=document_ids, path_glob=path_glob)
        selected = await KnowledgeDocumentSelector.resolve(
            collections,
            KnowledgeDocumentSelection(any_of=[criteria]),
            MAX_DOCUMENTS,
            scope.restricting_glob,
            restricting_types=scope.restricting_types,
            strict_types=scope.strict_types,
        )
        if not selected.documents:
            raise LookupError(
                f"Nothing to copy: no document matches that you may read here. {scope.describe()} "
                "List the documents to get valid ids and paths."
            )
        return selected

    async def _tell_user(self, report: KnowledgeDocumentCopyReport) -> None:
        """The copies stay in the user's files, so they are told where, but not again for copies already there. My Files
        lists a conversation's folder under the chat's title, so the hint does not give its id."""
        paths = report.new_paths
        if not paths:
            return
        t = self.context.t
        prefix = f"{SandboxCopies.FOLDER}/{KNOWLEDGE_FOLDER}/"
        await self.context.displayer.display_notice(
            NoticeKind.KNOWLEDGE_COPIED,
            t("agent.knowledge_documents.notice.copied"),
            items=[path.removeprefix(prefix) for path in paths],
            hint=t("agent.knowledge_documents.notice.copied_hint", folder=f"{SandboxCopies.FOLDER}/{KNOWLEDGE_FOLDER}"),
        )
