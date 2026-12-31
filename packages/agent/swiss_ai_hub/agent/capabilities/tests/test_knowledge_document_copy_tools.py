"""Knowledge documents reach the code sandbox as they are stored, only from the run's scope, and one that cannot be
copied is named instead of failing the others."""

import posixpath
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import ChatFeature, NoticeKind
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    DocumentType,
    KnowledgeDocument,
    KnowledgeDocumentListing,
    KnowledgeDocumentNotFoundError,
    KnowledgeDocumentOriginal,
    KnowledgeDocumentOriginals,
    KnowledgeDocumentPendingError,
    KnowledgeDocumentReader,
    KnowledgeDocumentSummary,
)
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.infrastructure import OpenTerminalError, SandboxDiskSpace
from swiss_ai_hub.core.testing.auth_utils import fake_user
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.capabilities.knowledge_documents import knowledge_document_copier
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_config import KnowledgeDocumentConfig
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_copy_tools import (
    COPY_KNOWLEDGE_DOCUMENTS_TOOL,
    MAX_DOCUMENTS,
    KnowledgeDocumentCopyTools,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_fields import KnowledgeDocumentFields
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_scope import KnowledgeDocumentScope
from swiss_ai_hub.agent.capabilities.sandbox import sandbox_workspace
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

THREAD = "65f1c0ffee00000000000001"
COPIES = f"conversations/{THREAD}/copies"
FINANCE = BucketNamespacePair(bucket_name="finance-db", namespace_name="reports")
LEGAL = BucketNamespacePair(bucket_name="legal-db", namespace_name="contracts")
SALES = "2026/sales.xlsx"
CONTRACT = "contracts/acme.pdf"


class CopyToolsConfig(KnowledgeDocumentFields, AgentConfig):
    pass


class FakeSandbox:
    """A sandbox home in memory, answering as open-terminal does; `refused` names files it will not take."""

    openwebui_user_id = "owui-1"

    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, float]] = {}
        self.refused: dict[str, int] = {}
        self.capacity = 1_000_000
        self.clock = 1000.0

    def put(self, path: str, content: bytes) -> None:
        self.clock += 1
        self.files[path] = (content, self.clock)

    async def upload(self, directory: str, filename: str, content: bytes) -> dict[str, Any]:
        if filename in self.refused:
            raise OpenTerminalError("no", self.refused[filename])
        self.put(posixpath.join(directory, filename), content)
        return {}

    async def write_file(self, path: str, content: str) -> dict[str, Any]:
        self.put(path, content.encode())
        return {}

    async def view(self, path: str) -> tuple[bytes, str]:
        if path not in self.files:
            raise OpenTerminalError("404: File not found", 404)
        return self.files[path][0], "application/json"

    async def disk_space(self) -> SandboxDiskSpace:
        used = sum(len(content) for content, _ in self.files.values())
        return SandboxDiskSpace(total=self.capacity, free=self.capacity - used)

    async def list_files(self, directory: str) -> dict[str, Any]:
        entries = [
            {"name": posixpath.basename(path), "size": len(content), "modified": modified}
            for path, (content, modified) in self.files.items()
            if posixpath.dirname(path) == directory
        ]
        if not entries:
            raise OpenTerminalError("404: Directory not found", 404)
        return {"entries": entries}


def _summary(path: str, document_type: DocumentType | None = None) -> KnowledgeDocumentSummary:
    filename = posixpath.basename(path)
    return KnowledgeDocumentSummary(
        id=f"id-{path}",
        collection=FINANCE,
        path=path,
        filename=filename,
        title=filename,
        file_type=filename.rsplit(".", 1)[-1],
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
        document_type=document_type,
        document_types=[document_type] if document_type else [],
    )


def _tools(enabled: bool = True) -> KnowledgeDocumentCopyTools:
    displayer = MagicMock(spec=EventDisplayer)
    displayer.display_notice = AsyncMock()
    redis = MagicMock()
    redis.lock.return_value = AsyncMock(acquire=AsyncMock(return_value=True))
    return KnowledgeDocumentCopyTools(
        ToolContext(
            agent_config=CopyToolsConfig(
                agent_id="copies",
                name=LocaleString(en="Copies"),
                description=LocaleString(en="Copies fixture"),
                knowledge_documents=KnowledgeDocumentConfig(enabled=enabled),
            ),
            displayer=displayer,
            t=AgentLocaleHandler("en"),
            user=fake_user(),
            topic=AgentInstanceTopic(
                agent_class="UniversalAgent",
                agent_id="copies",
                thread_id=THREAD,
                display_id="65f1c0ffee00000000000002",
                run_id="65f1c0ffee00000000000003",
                event_type="control_event",
                event_name="ToolCallApprovedEvent",
                event_id="65f1c0ffee00000000000004",
            ),
            run_context=MagicMock(redis=redis),
        )
    )


@pytest.fixture
def sandbox() -> Any:
    home = FakeSandbox()
    with (
        patch.object(sandbox_workspace.OpenWebuiAccountEntity, "openwebui_id_of", return_value="owui-1"),
        patch.object(sandbox_workspace, "OpenTerminalClient", return_value=home),
    ):
        yield home


@pytest.fixture
def knowledge() -> Any:
    """The listed documents, their originals by path (None: only text is stored) and the scope they are read in."""
    stub = MagicMock()
    stub.paths = [SALES, CONTRACT]
    stub.originals = {SALES: b"workbook", CONTRACT: b"%PDF"}
    stub.sizes = {}
    stub.glob = None
    stub.restricting_types = []
    stub.strict_types = False
    stub.types = {}

    async def list_documents(collections: list[BucketNamespacePair], *_: object) -> KnowledgeDocumentListing:
        listed = [_summary(path, stub.types.get(path)) for path in stub.paths] if FINANCE in collections else []
        return KnowledgeDocumentListing.from_summaries(listed)

    async def find(document: KnowledgeDocumentSummary) -> KnowledgeDocumentOriginal | None:
        content = stub.originals.get(document.path)
        if content is None:
            return None
        size = stub.sizes.get(document.path, len(content))
        return KnowledgeDocumentOriginal(bucket="b", key=document.path, size=size, version=str(hash(content)))

    async def download(original: KnowledgeDocumentOriginal) -> bytes:
        return stub.originals[original.key]

    async def load(_: object, document_id: str) -> KnowledgeDocument:
        path = document_id.removeprefix("id-")
        text = f"Text of {path}"
        return KnowledgeDocument(summary=_summary(path), text=text, start=0, end=len(text), text_length=len(text))

    async def scope(_: object) -> KnowledgeDocumentRunScope:
        return KnowledgeDocumentRunScope(
            collections=[
                KnowledgeDocumentCollection(identifier="finance/reports", collection=FINANCE, label="Reports"),
                KnowledgeDocumentCollection(identifier="legal/contracts", collection=LEGAL, label="Legal"),
            ],
            restricting_glob=stub.glob,
            restricting_types=stub.restricting_types,
            strict_types=stub.strict_types,
        )

    stub.load = AsyncMock(side_effect=load)
    stub.download = AsyncMock(side_effect=download)
    with (
        patch.object(KnowledgeDocumentReader, "list_documents", list_documents),
        patch.object(KnowledgeDocumentReader, "load_document", stub.load),
        patch.object(KnowledgeDocumentOriginals, "find", find),
        patch.object(KnowledgeDocumentOriginals, "download", stub.download),
        patch.object(KnowledgeDocumentScope, "for_tool", scope),
    ):
        yield stub


def test_the_tool_needs_the_document_tools_on_and_the_code_interpreter() -> None:
    assert _tools().spec_functions == [COPY_KNOWLEDGE_DOCUMENTS_TOOL]
    assert _tools(enabled=False).spec_functions == []
    options = ToolOptions.of_function(KnowledgeDocumentCopyTools.copy_knowledge_documents)
    assert options.chat_feature == ChatFeature.CODE_INTERPRETER


@pytest.mark.asyncio
async def test_the_original_lands_unchanged_under_its_collection_and_path(
    sandbox: FakeSandbox, knowledge: MagicMock
) -> None:
    result = await _tools().copy_knowledge_documents(document_ids=[f"id-{SALES}"])

    assert sandbox.files[f"{COPIES}/knowledge/finance/reports/{SALES}"][0] == b"workbook"
    assert f"- copies/knowledge/finance/reports/{SALES}" in result
    assert CONTRACT not in result


@pytest.mark.asyncio
async def test_a_folder_is_copied_by_glob_as_original_and_text(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    await _tools().copy_knowledge_documents(path_glob="contracts/**", content="both")

    folder = f"{COPIES}/knowledge/finance/reports"
    assert sandbox.files[f"{folder}/{CONTRACT}"][0] == b"%PDF"
    assert sandbox.files[f"{folder}/{CONTRACT}.md"][0] == f"Text of {CONTRACT}".encode()
    assert f"{folder}/{SALES}" not in sandbox.files


@pytest.mark.asyncio
async def test_the_profiles_glob_bounds_what_is_copied(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    knowledge.glob = "2026/**"

    tools = _tools()
    with pytest.raises(LookupError, match="Nothing to copy"):
        await tools.copy_knowledge_documents(document_ids=[f"id-{CONTRACT}"])

    assert sandbox.files == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(("strict", "copied"), [(False, {"a.pdf", "c.pdf"}), (True, {"a.pdf"})])
async def test_the_profiles_types_bound_what_is_copied(
    sandbox: FakeSandbox, knowledge: MagicMock, strict: bool, copied: set[str]
) -> None:
    knowledge.paths = ["a.pdf", "b.pdf", "c.pdf"]
    knowledge.originals = dict.fromkeys(knowledge.paths, b"%PDF")
    knowledge.types = {"a.pdf": DocumentType.INVOICE, "b.pdf": DocumentType.POLICY}
    knowledge.restricting_types, knowledge.strict_types = [DocumentType.INVOICE], strict

    await _tools().copy_knowledge_documents(path_glob="**")

    assert {posixpath.basename(path) for path in sandbox.files} - {".copies.json"} == copied


@pytest.mark.asyncio
async def test_an_id_out_of_the_scope_is_named_and_the_others_are_copied(
    sandbox: FakeSandbox, knowledge: MagicMock
) -> None:
    result = await _tools().copy_knowledge_documents(document_ids=[f"id-{SALES}", "foreign"])

    assert "still being ingested: foreign." in result
    assert f"{COPIES}/knowledge/finance/reports/{SALES}" in sandbox.files


@pytest.mark.asyncio
async def test_a_call_naming_nothing_or_an_unknown_collection_fails(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    tools = _tools()
    with pytest.raises(ValueError, match="Name the documents"):
        await tools.copy_knowledge_documents()
    with pytest.raises(ValueError, match="content must be one of original, text, both"):
        await tools.copy_knowledge_documents(path_glob="**", content="markdown")
    with pytest.raises(LookupError, match="No collection 'hr/people'"):
        await tools.copy_knowledge_documents(path_glob="**", collection="hr/people")


@pytest.mark.asyncio
async def test_a_named_collection_is_the_only_one_copied_from(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    result = await _tools().copy_knowledge_documents(path_glob="**", collection="finance/reports")

    assert result.startswith("Of the files asked for, 2 are in the code sandbox.")
    tools = _tools()
    with pytest.raises(LookupError, match="Nothing to copy"):
        await tools.copy_knowledge_documents(path_glob="**", collection="legal/contracts")


@pytest.mark.asyncio
async def test_a_document_without_an_original_is_pointed_at_its_text(
    sandbox: FakeSandbox, knowledge: MagicMock
) -> None:
    knowledge.originals[CONTRACT] = None

    result = await _tools().copy_knowledge_documents(path_glob="**")

    assert "content='text':\n- knowledge/finance/reports/contracts/acme.pdf" in result
    assert f"- copies/knowledge/finance/reports/{SALES}" in result
    assert "call again" not in await _tools().copy_knowledge_documents(path_glob="**", content="both")


@pytest.mark.asyncio
async def test_a_document_ingested_again_since_the_listing_is_skipped(
    sandbox: FakeSandbox, knowledge: MagicMock
) -> None:
    knowledge.load.side_effect = KnowledgeDocumentPendingError("x", FINANCE)

    result = await _tools().copy_knowledge_documents(path_glob="contracts/**", content="text")

    assert "ingested again" in result


@pytest.mark.asyncio
async def test_a_file_over_the_limit_is_never_fetched(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    knowledge.sizes[SALES] = 100_000_001

    result = await _tools().copy_knowledge_documents(path_glob="**")

    assert "at most 100 MB" in result
    assert [call.args[0].key for call in knowledge.download.await_args_list] == [CONTRACT]


@pytest.mark.asyncio
async def test_files_past_the_calls_total_are_left_for_another_call(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    with patch.object(knowledge_document_copier, "MAX_TOTAL_BYTES", len(b"workbook")):
        first = await _tools().copy_knowledge_documents(path_glob="**")
        second = await _tools().copy_knowledge_documents(path_glob="**")

    assert "call again for these:\n- knowledge/finance/reports/contracts/acme.pdf" in first
    assert "Copied:\n- copies/knowledge/finance/reports/contracts/acme.pdf" in second


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 500])
async def test_a_file_the_sandbox_refuses_does_not_fail_the_others(
    sandbox: FakeSandbox, knowledge: MagicMock, status: int
) -> None:
    sandbox.refused = {"sales.xlsx": status}

    result = await _tools().copy_knowledge_documents(path_glob="**")

    assert "refused them" in result
    assert f"{COPIES}/knowledge/finance/reports/{CONTRACT}" in sandbox.files


@pytest.mark.asyncio
async def test_a_sandbox_that_is_down_fails_the_call(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    sandbox.refused = {"sales.xlsx": 502}

    tools = _tools()
    with pytest.raises(OpenTerminalError):
        await tools.copy_knowledge_documents(path_glob="2026/**")


@pytest.mark.asyncio
async def test_more_documents_than_a_call_copies_are_said_to_be_missing(
    sandbox: FakeSandbox, knowledge: MagicMock
) -> None:
    knowledge.paths = [f"notes/{index:03}.txt" for index in range(MAX_DOCUMENTS + 1)]
    knowledge.originals = dict.fromkeys(knowledge.paths, b"note")

    result = await _tools().copy_knowledge_documents(path_glob="**")

    assert f"INCOMPLETE: more than {MAX_DOCUMENTS} documents match" in result
    assert "notes/050.txt" not in result


@pytest.mark.asyncio
async def test_the_user_is_told_once_where_new_copies_lie(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    tools = _tools()

    await tools.copy_knowledge_documents(path_glob="**")
    again = await tools.copy_knowledge_documents(path_glob="**")

    assert "Already there and up to date:" in again
    tools.context.displayer.display_notice.assert_awaited_once()
    call = tools.context.displayer.display_notice.await_args
    assert call.args[0] == NoticeKind.KNOWLEDGE_COPIED
    assert sorted(call.kwargs["items"]) == [f"finance/reports/{SALES}", f"finance/reports/{CONTRACT}"]
    assert "this chat's folder under copies/knowledge" in call.kwargs["hint"]


@pytest.mark.asyncio
async def test_a_copy_the_user_edited_is_kept_and_said_to_differ(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    tools = _tools()
    await tools.copy_knowledge_documents(document_ids=[f"id-{SALES}"])
    sandbox.put(f"{COPIES}/knowledge/finance/reports/{SALES}", b"edited!!")
    knowledge.originals[SALES] = b"newer workbook"

    result = await tools.copy_knowledge_documents(document_ids=[f"id-{SALES}"])

    assert "Kept as it is" in result
    assert sandbox.files[f"{COPIES}/knowledge/finance/reports/{SALES}"][0] == b"edited!!"


@pytest.mark.asyncio
async def test_a_text_never_replaces_the_original_that_has_its_path(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    knowledge.paths = ["a.pdf", "a.pdf.md"]
    knowledge.originals = {"a.pdf": b"%PDF", "a.pdf.md": b"someone's notes"}

    result = await _tools().copy_knowledge_documents(path_glob="**", content="both")

    assert "since another document's copy has that path; delete that copy first if you need this one:" in result
    copy = f"{COPIES}/knowledge/finance/reports/a.pdf.md"
    assert sandbox.files[copy][0] == b"Text of a.pdf"
    await _tools().copy_knowledge_documents(document_ids=["id-a.pdf.md"])
    assert sandbox.files[copy][0] == b"Text of a.pdf"
    del sandbox.files[copy]
    await _tools().copy_knowledge_documents(document_ids=["id-a.pdf.md"])
    assert sandbox.files[copy][0] == b"someone's notes"


@pytest.mark.asyncio
async def test_a_document_removed_while_copying_does_not_fail_the_others(
    sandbox: FakeSandbox, knowledge: MagicMock
) -> None:
    download = knowledge.download.side_effect

    async def gone(original: KnowledgeDocumentOriginal) -> bytes:
        if original.key == SALES:
            raise KnowledgeDocumentNotFoundError(SALES, [])
        return await download(original)

    knowledge.download.side_effect = gone

    result = await _tools().copy_knowledge_documents(path_glob="**")

    assert f"were removed:\n- knowledge/finance/reports/{SALES}" in result
    assert f"{COPIES}/knowledge/finance/reports/{CONTRACT}" in sandbox.files


@pytest.mark.asyncio
async def test_ids_past_the_limit_are_named_to_be_asked_for_again(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    knowledge.paths = [f"notes/{index:03}.txt" for index in range(MAX_DOCUMENTS + 2)]
    knowledge.originals = dict.fromkeys(knowledge.paths, b"note")
    ids = [f"id-{path}" for path in knowledge.paths]

    result = await _tools().copy_knowledge_documents(document_ids=ids)

    assert f"Call again with the ids left out: {ids[-2]}, {ids[-1]}." in result
    assert "Narrow path_glob" not in result


@pytest.mark.asyncio
async def test_the_user_is_told_of_copies_made_before_the_call_failed(
    sandbox: FakeSandbox, knowledge: MagicMock
) -> None:
    sandbox.refused = {"acme.pdf": 502}
    knowledge.paths = [SALES, CONTRACT]
    tools = _tools()

    with pytest.raises(OpenTerminalError):
        await tools.copy_knowledge_documents(path_glob="**")

    assert tools.context.displayer.display_notice.await_args.kwargs["items"] == [f"finance/reports/{SALES}"]


@pytest.mark.asyncio
async def test_edited_copies_leave_the_calls_total_to_the_others(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    folder = f"{COPIES}/knowledge/finance/reports"
    sandbox.put(f"{folder}/{SALES}", b"edited by the user")

    with patch.object(knowledge_document_copier, "MAX_TOTAL_BYTES", len(b"workbook")):
        result = await _tools().copy_knowledge_documents(path_glob="**")

    assert sandbox.files[f"{folder}/{CONTRACT}"][0] == b"%PDF"
    assert result.index("Kept as it is") < result.index("\nCopied:")


@pytest.mark.asyncio
async def test_a_document_without_any_text_is_said_to_have_none(sandbox: FakeSandbox, knowledge: MagicMock) -> None:
    knowledge.load.side_effect = None
    knowledge.load.return_value = KnowledgeDocument(summary=_summary(CONTRACT), text="", start=0, end=0, text_length=0)

    result = await _tools().copy_knowledge_documents(path_glob="contracts/**", content="text")

    assert "Not copied, since no text was found in them:" in result


@pytest.mark.asyncio
async def test_a_document_the_shared_sandbox_has_no_room_for_is_named_and_not_fetched(
    sandbox: FakeSandbox, knowledge: MagicMock
) -> None:
    knowledge.sizes[SALES] = 900_000

    result = await _tools().copy_knowledge_documents(path_glob="**")

    assert "is almost full; calling again only helps once files were deleted there" in result
    assert f"delete in My Files:\n- knowledge/finance/reports/{SALES}" in result
    assert [call.args[0].key for call in knowledge.download.await_args_list] == [CONTRACT]
    assert f"{COPIES}/knowledge/finance/reports/{CONTRACT}" in sandbox.files
