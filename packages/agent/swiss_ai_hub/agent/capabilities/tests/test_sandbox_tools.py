"""How agents work in the user's code sandbox: in a folder per conversation that holds its attached files, and with
every file shown to the user copied into our storage so the answer keeps it."""

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import ChatFeature, SandboxFileDisplayedEvent, UserUploadedFile
from swiss_ai_hub.core.generative_ai import ExtractedDocument, ExtractedTableFile
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.infrastructure import ConversationAttachments, OpenTerminalError
from swiss_ai_hub.core.testing.auth_utils import fake_user
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_tables import ExtractedTables
from swiss_ai_hub.agent.capabilities.record_extraction.lost_tables import LostTables
from swiss_ai_hub.agent.capabilities.sandbox import sandbox_workspace
from swiss_ai_hub.agent.capabilities.sandbox.sandbox_tools import SandboxTools
from swiss_ai_hub.agent.capabilities.sandbox.sandbox_workspace import SandboxWorkspace
from swiss_ai_hub.agent.capabilities.sandbox.user_files_tools import UserFilesTools
from swiss_ai_hub.agent.capabilities.tests.test_record_extraction_capability import _kept_in, _Thread
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_rule import ToolApprovalRule
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approvals import ToolApprovals
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig
from swiss_ai_hub.agent.capabilities.tool_loop.tool_set import ToolSet
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

THREAD = "65f1c0ffee00000000000001"
USER_FILE_PAGES = "swiss_ai_hub.agent.capabilities.sandbox.user_file_pages"
REPORT = UserUploadedFile(filename="sales.csv", file_type="text/csv", file_id="0f8fad5b-d9cb-469f-a165-70867728950e")
TABLE = ExtractedTableEntry(
    extraction_id="x1",
    file=ExtractedTableFile(
        bucket="agent-files", key="record-extraction/x1/t.csv", filename="invoice_2026.csv", size=9, row_count=1
    ),
    locale="en",
)


def _topic() -> AgentInstanceTopic:
    return AgentInstanceTopic(
        agent_class="UniversalAgent",
        agent_id="assistant",
        thread_id=THREAD,
        display_id="65f1c0ffee00000000000002",
        run_id="65f1c0ffee00000000000003",
        event_type="control_event",
        event_name="ToolCallApprovedEvent",
        event_id="65f1c0ffee00000000000004",
    )


def _extracted(content: str, pages: int) -> ExtractedDocument:
    return ExtractedDocument(
        title="Report",
        content=content,
        content_type="application/pdf",
        source_filename="q1.pdf",
        document_parser="MineruLoader",
        number_of_pages=pages,
    )


def _client(present: list[str] | None = None, staged: dict[str, str] | None = None) -> MagicMock:
    async def view(path: str) -> tuple[bytes, str]:
        if not path.endswith(ConversationAttachments.RECORD):
            return b"\x89PNG", "image/png"
        if staged is None:
            raise OpenTerminalError("404: File not found", 404)
        return json.dumps(staged).encode(), "application/json"

    client = MagicMock()
    client.list_files = AsyncMock(return_value={"entries": [{"name": name} for name in present or []]})
    client.upload = AsyncMock(return_value={})
    client.write_file = AsyncMock(return_value={})
    client.mkdir = AsyncMock(return_value={})
    client.execute = AsyncMock(return_value={"status": "done", "exit_code": 0, "output": [{"data": "42\r\n"}]})
    client.glob = AsyncMock(return_value={"matches": []})
    client.view = AsyncMock(side_effect=view)
    return client


class _RunValues:
    """The run context's values, kept in memory. The tools reach the thread's store through its `redis`."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.redis = MagicMock()

    async def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    async def set(self, key: str, value: Any) -> None:
        self.values[key] = value


def _context(files: list[UserUploadedFile] | None = None) -> ToolContext:
    displayer = MagicMock(spec=EventDisplayer)
    displayer.display_event = AsyncMock()
    return ToolContext(
        agent_config=AgentConfig(
            agent_id="sandbox-test", name=LocaleString(en="Sandbox"), description=LocaleString(en="Sandbox fixture")
        ),
        displayer=displayer,
        t=AgentLocaleHandler("en"),
        user=fake_user(),
        files=files or [],
        topic=_topic(),
    )


@pytest.fixture
def s3() -> Any:
    with patch.object(sandbox_workspace, "create_s3_client") as create:
        create.return_value.get_object.return_value = {"Body": MagicMock(read=MagicMock(return_value=b"a,b\n1,2"))}
        yield create.return_value


@pytest.fixture
def context() -> Any:
    """A run whose context keeps what the tools store, in a conversation without extracted tables."""
    with patch.object(ExtractedTables, "load", AsyncMock(return_value=[])):
        yield _context().model_copy(update={"run_context": _RunValues()})


@pytest.fixture
def sandbox() -> Any:
    client = _client()
    with (
        patch.object(sandbox_workspace.OpenWebuiAccountEntity, "openwebui_id_of", return_value="owui-1"),
        patch.object(sandbox_workspace, "OpenTerminalClient", return_value=client) as created,
    ):
        client.created = created
        yield client


class TestPaths:
    workspace = SandboxWorkspace(_client(), fake_user(), _topic(), [])

    def test_a_relative_path_lies_in_the_conversation_folder(self) -> None:
        assert self.workspace.path("out/chart.png") == f"conversations/{THREAD}/out/chart.png"

    def test_a_tilde_path_lies_in_the_home(self) -> None:
        assert self.workspace.path("~/notes.txt") == "notes.txt"
        assert self.workspace.path("~") == "."

    @pytest.mark.parametrize("path", ["/etc/passwd", "/proc/1/environ", "../../../etc", "~/../other", "a\0b"])
    def test_a_path_outside_the_home_is_refused(self, path: str) -> None:
        with pytest.raises(OpenTerminalError):
            self.workspace.path(path)


class TestAttachedFiles:
    @pytest.mark.asyncio
    async def test_attached_files_are_placed_in_the_conversation_folder(self, s3: Any) -> None:
        client = _client()

        await SandboxWorkspace(client, fake_user(), _topic(), [REPORT]).prepare()

        s3.get_object.assert_called_once_with(
            Bucket="agent-files", Key=f"UniversalAgent/assistant/{REPORT.file_id}/sales.csv"
        )
        client.upload.assert_awaited_once_with(f"conversations/{THREAD}", "sales.csv", b"a,b\n1,2")
        client.write_file.assert_awaited_once_with(
            f"conversations/{THREAD}/.attached_files.json", json.dumps({REPORT.file_id: "sales.csv"})
        )

    @pytest.mark.asyncio
    async def test_a_staged_file_is_not_placed_again_even_after_the_code_deleted_it(self, s3: Any) -> None:
        client = _client(present=[], staged={REPORT.file_id: "sales.csv"})

        await SandboxWorkspace(client, fake_user(), _topic(), [REPORT]).prepare()

        client.upload.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_new_file_with_a_taken_name_is_placed_beside_the_first(self, s3: Any) -> None:
        newer = REPORT.model_copy(update={"file_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7"})
        client = _client(present=["sales.csv"], staged={REPORT.file_id: "sales.csv"})

        await SandboxWorkspace(client, fake_user(), _topic(), [REPORT, newer]).prepare()

        client.upload.assert_awaited_once_with(f"conversations/{THREAD}", "sales (2).csv", b"a,b\n1,2")

    @pytest.mark.asyncio
    async def test_two_files_with_one_name_on_one_message_both_stay(self, s3: Any) -> None:
        other = REPORT.model_copy(update={"file_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7"})
        client = _client()

        await SandboxWorkspace(client, fake_user(), _topic(), [REPORT, other]).prepare()

        assert [call.args[1] for call in client.upload.await_args_list] == ["sales.csv", "sales (2).csv"]

    @pytest.mark.asyncio
    async def test_a_message_without_files_only_creates_the_folder_commands_run_in(self) -> None:
        client = _client()

        await SandboxWorkspace(client, fake_user(), _topic(), []).prepare()

        client.mkdir.assert_awaited_once_with(f"conversations/{THREAD}")
        client.view.assert_not_awaited()
        client.list_files.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_new_conversation_starts_with_no_folder(self, s3: Any) -> None:
        client = _client()
        client.list_files = AsyncMock(side_effect=OpenTerminalError("404: Directory not found", 404))

        await SandboxWorkspace(client, fake_user(), _topic(), [REPORT]).prepare()

        client.upload.assert_awaited_once()


class TestExtractedTables:
    @pytest.mark.asyncio
    async def test_an_extracted_table_is_placed_beside_the_attached_files(self, s3: Any) -> None:
        client = _client()

        with patch.object(sandbox_workspace.ExtractionFileStore, "owned_by", AsyncMock(return_value=True)):
            await SandboxWorkspace(client, fake_user(), _topic(), [REPORT], [TABLE]).prepare()

        assert [call.args[1] for call in client.upload.await_args_list] == ["sales.csv", "invoice_2026_x1.csv"]
        s3.get_object.assert_any_call(Bucket="agent-files", Key="record-extraction/x1/t.csv")
        record = json.loads(client.write_file.await_args.args[1])
        assert record == {REPORT.file_id: "sales.csv", "extracted-table:x1": "invoice_2026_x1.csv"}

    @pytest.mark.asyncio
    async def test_a_table_placed_once_is_neither_placed_again_nor_looked_up_in_storage(self, s3: Any) -> None:
        client = _client(present=[], staged={"extracted-table:x1": "invoice_2026_x1.csv"})
        exists = AsyncMock(side_effect=ConnectionError("storage unreachable"))

        with patch.object(sandbox_workspace.ExtractionFileStore, "owned_by", exists):
            await SandboxWorkspace(client, fake_user(), _topic(), [], [TABLE]).prepare()

        client.upload.assert_not_awaited()
        exists.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_tables_sharing_a_filename_are_placed_under_the_names_the_results_give(self, s3: Any) -> None:
        later = TABLE.model_copy(update={"extraction_id": "65f1c0ffee0000000000abcd"})
        client = _client()

        with patch.object(sandbox_workspace.ExtractionFileStore, "owned_by", AsyncMock(return_value=True)):
            await SandboxWorkspace(client, fake_user(), _topic(), [], [TABLE, later]).prepare()

        names = [call.args[1] for call in client.upload.await_args_list]
        assert names == ["invoice_2026_x1.csv", "invoice_2026_00abcd.csv"]
        assert names == [SandboxWorkspace.table_filename(t.extraction_id, t.file.filename) for t in (TABLE, later)]

    @pytest.mark.asyncio
    async def test_an_expired_table_is_left_out_without_failing_the_call(self, s3: Any) -> None:
        client = _client()

        with patch.object(sandbox_workspace.ExtractionFileStore, "owned_by", AsyncMock(return_value=None)):
            await SandboxWorkspace(client, fake_user(), _topic(), [REPORT], [TABLE]).prepare()

        assert [call.args[1] for call in client.upload.await_args_list] == ["sales.csv"]

    @pytest.mark.asyncio
    async def test_a_table_extracted_for_another_person_in_the_conversation_is_not_placed(self, s3: Any) -> None:
        client = _client()

        with patch.object(sandbox_workspace.ExtractionFileStore, "owned_by", AsyncMock(return_value=False)):
            await SandboxWorkspace(client, fake_user(), _topic(), [REPORT], [TABLE]).prepare()

        assert [call.args[1] for call in client.upload.await_args_list] == ["sales.csv"]

    @pytest.mark.asyncio
    async def test_the_tools_place_the_tables_kept_in_the_conversation(self, sandbox: Any, s3: Any) -> None:
        context = _context()
        context.run_context = _Thread()
        context.run_context.redis = MagicMock()

        with (
            patch.object(ExtractedTables, "load", AsyncMock(return_value=[TABLE])) as load,
            patch.object(sandbox_workspace.ExtractionFileStore, "owned_by", AsyncMock(return_value=True)),
        ):
            await SandboxTools(context).run_command("ls")

        assert load.await_args.args[1] == "sandbox-test"
        sandbox.upload.assert_awaited_once_with(f"conversations/{THREAD}", "invoice_2026_x1.csv", b"a,b\n1,2")

    @pytest.mark.asyncio
    async def test_a_run_outside_a_conversation_places_no_table(self) -> None:
        assert await ExtractedTables.of_run(None, _topic(), "sandbox-test") == []


class TestLostTables:
    """A table's file the user deleted in their files, which is not placed again."""

    @staticmethod
    async def _run(command: str, context: ToolContext, owned: bool | None = None) -> str:
        with (
            patch.object(ExtractedTables, "load", AsyncMock(return_value=[TABLE])),
            patch.object(sandbox_workspace.ExtractionFileStore, "owned_by", AsyncMock(return_value=owned)),
        ):
            return await SandboxTools(context).run_command(command)

    @staticmethod
    def _in_conversation() -> ToolContext:
        context = _context()
        context.run_context = _Thread()
        context.run_context.redis = MagicMock()
        return context

    @pytest.mark.asyncio
    async def test_code_failing_on_a_deleted_table_and_what_runs_after_it_tell_the_user(self, sandbox: Any) -> None:
        missing = "FileNotFoundError: No such file or directory: 'invoice_2026_x1.csv'"
        failed = {"status": "done", "exit_code": 1, "output": [{"data": missing}]}
        again = {"status": "done", "exit_code": 0, "output": [{"data": "8.5"}]}
        sandbox.execute = AsyncMock(side_effect=[failed, again])
        context = self._in_conversation()

        first = await self._run("python3 average.py", context)
        second = await self._run("python3 average_again.py", context)

        assert "the earlier table invoice_2026.csv (1 rows) is gone" in first
        assert "the earlier table invoice_2026.csv (1 rows) is gone" in second

    @pytest.mark.asyncio
    async def test_a_table_in_the_folder_or_not_named_is_not_reported(self, sandbox: Any) -> None:
        context = self._in_conversation()

        assert "gone" not in await self._run("python3 other.py", context)
        sandbox.list_files = AsyncMock(
            side_effect=[{"entries": [{"name": "invoice_2026_x1.csv", "type": "file"}]}, {"entries": []}]
        )
        assert "gone" not in await self._run("mv invoice_2026_x1.csv old.csv", context)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("exit_code", "in_a_subfolder", "gone"),
        [(0, True, False), (0, False, True), (1, True, False), (1, False, True)],
    )
    async def test_a_table_moved_into_a_subfolder_is_not_gone_whether_or_not_the_command_failed(
        self, sandbox: Any, exit_code: int, in_a_subfolder: bool, gone: bool
    ) -> None:
        sandbox.execute = AsyncMock(return_value={"status": "done", "exit_code": exit_code, "output": []})
        sandbox.glob = AsyncMock(return_value={"matches": [{"path": "data/x"}] if in_a_subfolder else []})

        result = await self._run("python3 -c 'read(\"data/invoice_2026_x1.csv\")'", self._in_conversation())

        assert ("is gone" in result) is gone

    @pytest.mark.asyncio
    async def test_a_table_extracted_for_another_person_is_not_called_gone(self, sandbox: Any) -> None:
        assert "gone" not in await self._run("cat invoice_2026_x1.csv", self._in_conversation(), owned=False)

    @staticmethod
    def _with_table_tools(disabled: list[str]) -> ToolContext:
        context = TestLostTables._in_conversation()
        context.agent_config = _kept_in(disabled=disabled)["agent_config"]
        return context

    @pytest.mark.asyncio
    async def test_a_deleted_copy_of_a_table_still_stored_points_at_its_rows_instead(self, sandbox: Any) -> None:
        context = self._with_table_tools(disabled=[])

        with patch.object(SandboxWorkspace, "prepare", AsyncMock()):
            result = await self._run("cat invoice_2026_x1.csv", context, owned=True)
            later = await self._run("python3 other.py", context, owned=True)

        for content in (result, later):
            assert "is gone" not in content
            assert "The earlier table invoice_2026.csv (1 rows) is not in this conversation's folder" in content
            assert "its rows are still stored" in content
            assert "work on them with aggregate_extracted_table or read_extracted_table_rows instead" in content

    @pytest.mark.asyncio
    async def test_a_deleted_copy_names_only_the_table_tools_left_on(self, sandbox: Any) -> None:
        one_left = self._with_table_tools(disabled=["read_extracted_table_rows"])
        none_left = self._with_table_tools(disabled=["read_extracted_table_rows", "aggregate_extracted_table"])

        with patch.object(SandboxWorkspace, "prepare", AsyncMock()):
            by_figures = await self._run("cat invoice_2026_x1.csv", one_left, owned=True)
            unreadable = await self._run("cat invoice_2026_x1.csv", none_left, owned=True)

        assert "work on them with aggregate_extracted_table instead" in by_figures
        assert "its rows are still stored:** only extracting them again brings them back" in unreadable
        assert "is gone" not in unreadable
        assert "aggregate_extracted_table" not in unreadable

    @pytest.mark.asyncio
    async def test_a_table_whose_rows_expire_after_its_copy_was_deleted_is_only_called_gone(self, sandbox: Any) -> None:
        context = self._with_table_tools(disabled=[])

        with patch.object(SandboxWorkspace, "prepare", AsyncMock()):
            await self._run("cat invoice_2026_x1.csv", context, owned=True)
            result = await self._run("cat invoice_2026_x1.csv", context, owned=None)

        assert "invoice_2026.csv (1 rows) is gone" in result
        assert "still stored" not in result

    @pytest.mark.asyncio
    async def test_a_folder_that_cannot_be_listed_afterwards_keeps_the_output_of_the_command(
        self, sandbox: Any
    ) -> None:
        sandbox.execute = AsyncMock(return_value={"status": "done", "exit_code": 0, "output": [{"data": "8.5"}]})
        sandbox.list_files = AsyncMock(side_effect=[{"entries": []}, OpenTerminalError("The sandbox did not respond")])

        result = await self._run("python3 average.py", self._in_conversation())

        assert "finished successfully" in result
        assert "8.5" in result
        assert "Which files it created or changed is not known" in result

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "failure",
        [
            OpenTerminalError("The code sandbox cannot be reached."),
            EndpointConnectionError(endpoint_url="http://s3"),
            ClientError({"Error": {"Code": "503"}}, "HeadObject"),
        ],
    )
    async def test_a_failed_lookup_keeps_the_output_of_the_command_that_ran(
        self, sandbox: Any, failure: Exception
    ) -> None:
        sandbox.execute = AsyncMock(return_value={"status": "done", "exit_code": 0, "output": [{"data": "8.5"}]})
        sandbox.process_status = AsyncMock(
            return_value={"status": "done", "exit_code": 1, "output": [{"data": "invoice_2026_x1.csv"}]}
        )
        context = self._in_conversation()

        with (
            patch.object(ExtractedTables, "load", AsyncMock(return_value=[TABLE])),
            patch.object(SandboxWorkspace, "prepare", AsyncMock()),
            patch.object(sandbox_workspace.ExtractionFileStore, "owned_by", AsyncMock(side_effect=failure)),
        ):
            ran = await SandboxTools(context).run_command("cat invoice_2026_x1.csv")
            checked = await SandboxTools(context).get_process_status("p1")

        assert ran.endswith("8.5")
        assert checked.endswith("invoice_2026_x1.csv")
        assert "gone" not in ran + checked

    @pytest.mark.asyncio
    async def test_a_command_checked_on_later_repeats_it(self, sandbox: Any) -> None:
        context = self._in_conversation()
        await LostTables.add(context.run_context, TABLE)
        sandbox.process_status = AsyncMock(return_value={"status": "done", "exit_code": 0, "output": []})

        with patch.object(ExtractedTables, "load", AsyncMock(return_value=[])):
            assert "is gone" in await SandboxTools(context).get_process_status("p1")

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("exit_code", "gone"), [(1, True), (0, False)])
    async def test_a_command_left_running_that_fails_on_a_deleted_table_tells_the_user(
        self, sandbox: Any, exit_code: int, gone: bool
    ) -> None:
        output = [{"data": "invoice_2026_x1.csv"}]
        sandbox.process_status = AsyncMock(return_value={"status": "done", "exit_code": exit_code, "output": output})

        with (
            patch.object(ExtractedTables, "load", AsyncMock(return_value=[TABLE])),
            patch.object(sandbox_workspace.ExtractionFileStore, "owned_by", AsyncMock(return_value=None)),
        ):
            result = await SandboxTools(self._in_conversation()).get_process_status("p1")

        assert ("invoice_2026.csv (1 rows) is gone" in result) is gone


class TestTools:
    @pytest.mark.asyncio
    async def test_commands_run_as_the_user_in_the_conversation_folder(self, sandbox: Any) -> None:
        result = await SandboxTools(_context()).run_command("python3 -c 'print(6*7)'")

        sandbox.created.assert_called_once_with("owui-1")
        sandbox.execute.assert_awaited_once_with("python3 -c 'print(6*7)'", cwd=f"conversations/{THREAD}", wait=60)
        assert result == "Command finished successfully (exit code 0).\n42"

    @pytest.mark.asyncio
    async def test_a_spreadsheet_is_sent_to_code_instead_of_being_read_as_text(self, sandbox: Any) -> None:
        sandbox.read_file = AsyncMock()

        result = await SandboxTools(_context()).read_file("data/orders.xlsx")

        sandbox.read_file.assert_not_awaited()
        assert result.startswith("orders.xlsx is a spreadsheet or presentation")
        assert "run_command" in result

    @pytest.mark.asyncio
    async def test_a_failed_command_says_so_and_how_to_go_on(self, sandbox: Any) -> None:
        sandbox.execute = AsyncMock(return_value={"status": "done", "exit_code": 1, "output": [{"data": "KeyError"}]})

        result = await SandboxTools(_context()).run_command("python3 broken.py")

        assert result.startswith("Command failed (exit code 1). Read the error below and fix the command.")
        assert result.endswith("KeyError")

    @pytest.mark.asyncio
    async def test_the_files_a_command_made_or_changed_are_named_with_how_to_hand_them_over(self, sandbox: Any) -> None:
        before = {"entries": [{"name": "orders.xlsx", "type": "file", "size": 2_200_000, "modified": 1.0}]}
        after = {
            "entries": [
                {"name": "orders.xlsx", "type": "file", "size": 2_200_000, "modified": 1.0},
                {"name": "orders-net.xlsx", "type": "file", "size": 3_100_000, "modified": 2.0},
                {"name": ".attached_files.json", "type": "file", "size": 80, "modified": 2.0},
                {"name": "charts", "type": "directory", "modified": 2.0},
            ]
        }
        sandbox.list_files = AsyncMock(side_effect=[before, after])

        result = await SandboxTools(_context()).run_command("python3 net.py")

        assert result.endswith(
            "Files created or changed in the conversation folder: orders-net.xlsx (3.0 MB). "
            "Attach one for the user with display_file."
        )
        assert "orders.xlsx (" not in result

    @pytest.mark.asyncio
    async def test_a_command_still_running_says_how_to_follow_it(self, sandbox: Any) -> None:
        sandbox.execute = AsyncMock(return_value={"status": "running", "id": "p1", "output": [], "truncated": True})

        result = await SandboxTools(_context()).run_command("sleep 999", wait=1000)

        assert sandbox.execute.await_args.kwargs["wait"] == 300
        assert result.startswith("Still running as process p1; check on it with get_process_status.")
        assert "The output was cut" in result

    @pytest.mark.asyncio
    async def test_a_displayed_file_is_kept_and_shown_on_the_answer(self, sandbox: Any, s3: Any) -> None:
        context = _context()

        result = await SandboxTools(context).display_file("chart.png")

        sandbox.view.assert_awaited_once_with(f"conversations/{THREAD}/chart.png")
        put = s3.put_object.call_args.kwargs
        assert put["Bucket"] == "agent-files"
        assert put["Key"].startswith("UniversalAgent/assistant/")
        assert put["Key"].endswith("/chart.png")
        assert put["Body"] == b"\x89PNG"
        shown = context.displayer.display_event.await_args.args[0]
        assert isinstance(shown, SandboxFileDisplayedEvent)
        assert (shown.filename, shown.content_type, shown.size, shown.key) == ("chart.png", "image/png", 4, put["Key"])
        assert result == (
            "Attached chart.png (4 bytes) to your answer; the user gets it with a download link, "
            "so do not attach it again. The user sees only what you write after your last tool call as your answer: "
            "write the whole answer then, also what you already wrote before this call."
        )

    @pytest.mark.asyncio
    async def test_an_unchanged_file_is_attached_once_per_answer(
        self, sandbox: Any, s3: Any, context: ToolContext
    ) -> None:
        await SandboxTools(context).display_file("chart.png")

        result = await SandboxTools(context).display_file(f"~/conversations/{THREAD}/chart.png")

        context.displayer.display_event.assert_awaited_once()
        s3.put_object.assert_called_once()
        assert result == "chart.png is already attached to your answer, unchanged; do not attach it again."

    @pytest.mark.asyncio
    async def test_a_file_changed_since_is_attached_again(self, sandbox: Any, s3: Any, context: ToolContext) -> None:
        await SandboxTools(context).display_file("chart.png")
        sandbox.view = AsyncMock(return_value=(b"\x89PNG2", "image/png"))

        result = await SandboxTools(context).display_file("chart.png")

        assert context.displayer.display_event.await_count == 2
        assert result.startswith("Attached chart.png (5 bytes)")

    @pytest.mark.asyncio
    async def test_a_user_without_a_chat_account_has_no_sandbox(self) -> None:
        tools = SandboxTools(_context())

        with (
            patch.object(sandbox_workspace.OpenWebuiAccountEntity, "openwebui_id_of", return_value=None),
            pytest.raises(OpenTerminalError, match="no code sandbox"),
        ):
            await tools.list_files()


class TestOffer:
    def test_every_sandbox_tool_needs_code_interpreter_switched_on(self) -> None:
        tool_set = ToolSet.of((SandboxTools,))

        assert {tool_set.options(name).chat_feature for name in tool_set.names()} == {ChatFeature.CODE_INTERPRETER}

    def test_commands_and_file_changes_ask_once_per_conversation_by_default(self) -> None:
        tool_set = ToolSet.of((SandboxTools,))

        asking = {
            name: ToolApprovals.policy(name, tool_set.options(name), ToolLoopConfig())
            for name in tool_set.names()
            if ToolApprovals.policy(name, tool_set.options(name), ToolLoopConfig()) != ToolApprovalPolicy.NEVER
        }

        assert asking == dict.fromkeys(
            ["run_command", "send_process_input", "write_file", "replace_file_content"],
            ToolApprovalPolicy.ONCE_PER_THREAD,
        )

    def test_coverage_is_one_way_from_commands_to_input_and_file_changes(self) -> None:
        tool_set = ToolSet.of((SandboxTools,))

        covers = {name: tool_set.options(name).approval_covers for name in tool_set.names()}

        assert covers["run_command"] == ["send_process_input", "write_file", "replace_file_content"]
        assert covers["send_process_input"] == ["write_file", "replace_file_content"]
        assert covers["write_file"] == ["replace_file_content"]
        assert covers["replace_file_content"] == ["write_file"]
        assert not any("run_command" in covered for covered in covers.values())
        assert {name for name, covered in covers.items() if covered} == {
            "run_command",
            "send_process_input",
            "write_file",
            "replace_file_content",
        }

    def test_a_profile_rule_overrides_the_default(self) -> None:
        tool_set = ToolSet.of((SandboxTools,))
        strict = ToolLoopConfig(approvals=[ToolApprovalRule(tool="run_command", policy=ToolApprovalPolicy.EVERY_CALL)])

        policy = ToolApprovals.policy("run_command", tool_set.options("run_command"), strict)

        assert policy == ToolApprovalPolicy.EVERY_CALL

    @pytest.mark.asyncio
    async def test_the_asking_tools_take_an_optional_purpose_the_sandbox_never_receives(self, sandbox: Any) -> None:
        tool_set = ToolSet.of((SandboxTools,))
        definitions = await tool_set.definitions(_context(), ToolLoopConfig())
        asking = ["run_command", "send_process_input", "write_file", "replace_file_content"]

        for name in asking:
            assert tool_set.options(name).purpose_argument == "purpose"
            assert "purpose" in definitions[name].parameters["properties"]
            assert "purpose" not in definitions[name].parameters.get("required", [])
        assert all(tool_set.options(name).purpose_argument is None for name in tool_set.names() if name not in asking)

        sandbox.send_input = AsyncMock(return_value={})
        sandbox.replace_file_content = AsyncMock(return_value={})
        tools = SandboxTools(_context())
        await tools.run_command("python3 sum.py", purpose="Sum the Q3 revenue")
        await tools.send_process_input("p1", "yes\n", purpose="Confirm the prompt")
        await tools.write_file("sum.py", "print(1)", purpose="Write the script")
        await tools.replace_file_content("sum.py", "1", "2", purpose="Fix the script")

        sandbox.execute.assert_awaited_once_with("python3 sum.py", cwd=f"conversations/{THREAD}", wait=60)
        sandbox.send_input.assert_awaited_once_with("p1", "yes\n")
        sandbox.write_file.assert_awaited_with(f"conversations/{THREAD}/sum.py", "print(1)")
        sandbox.replace_file_content.assert_awaited_once_with(
            f"conversations/{THREAD}/sum.py", [{"target": "1", "replacement": "2", "allow_multiple": False}]
        )


class TestUserFiles:
    @pytest.mark.asyncio
    async def test_the_listing_is_the_user_s_whole_file_space_without_dotfiles(self, sandbox: Any) -> None:
        sandbox.list_files = AsyncMock(
            return_value={
                "entries": [{"name": "conversations", "type": "directory"}, {"name": ".cache", "type": "directory"}]
            }
        )

        result = await UserFilesTools(_context()).list_my_files()

        sandbox.list_files.assert_awaited_once_with(".")
        assert "conversations" in result
        assert ".cache" not in result

    @pytest.mark.asyncio
    async def test_a_file_is_read_relative_to_the_top_not_the_conversation(self, sandbox: Any) -> None:
        sandbox.read_file = AsyncMock(return_value={"content": "25 days"})

        result = await UserFilesTools(_context()).read_my_file("reports/q1.pdf")

        sandbox.read_file.assert_awaited_once_with("reports/q1.pdf", None, None)
        assert "25 days" in result

    @pytest.mark.asyncio
    @pytest.mark.parametrize("path", ["/proc/1/environ", ".ssh/id_rsa", f"conversations/{THREAD}/.attached_files.json"])
    async def test_a_path_outside_the_user_s_files_is_refused(self, sandbox: Any, path: str) -> None:
        sandbox.read_file = AsyncMock()
        tools = UserFilesTools(_context())

        with pytest.raises(OpenTerminalError):
            await tools.read_my_file(path)
        sandbox.read_file.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_pages_of_a_pdf_are_read_through_the_platform_s_extraction(self, sandbox: Any) -> None:
        sandbox.view = AsyncMock(return_value=(b"%PDF", "application/pdf"))
        sandbox.read_file = AsyncMock()
        document = _extracted("one\n<!-- PageBreak -->\ntwo\n<!-- PageBreak -->\nthree", pages=3)

        with patch(
            f"{USER_FILE_PAGES}.DocumentExtractor.extract_from_bytes", AsyncMock(return_value=document)
        ) as extract:
            result = json.loads(
                await UserFilesTools(_context()).read_my_file("reports/q1.pdf", first_page=2, last_page=9)
            )

        extract.assert_awaited_once_with(b"%PDF", "q1.pdf", "application/pdf")
        sandbox.read_file.assert_not_awaited()
        assert result == {
            "path": "reports/q1.pdf",
            "number_of_pages": 3,
            "pages": [{"page": 2, "text": "two"}, {"page": 3, "text": "three"}],
        }

    @pytest.mark.asyncio
    async def test_a_document_without_page_marks_is_sent_back_to_reading_by_line(self, sandbox: Any) -> None:
        sandbox.view = AsyncMock(return_value=(b"PK", "application/vnd.openxmlformats-officedocument.wordprocessingml"))
        document = _extracted("all the text", pages=4)

        with patch(f"{USER_FILE_PAGES}.DocumentExtractor.extract_from_bytes", AsyncMock(return_value=document)):
            result = json.loads(await UserFilesTools(_context()).read_my_file("notes.docx", first_page=2))

        assert "read it by lines" in result["error"]

    def test_the_tools_need_my_files_switched_on(self) -> None:
        tool_set = ToolSet.of((UserFilesTools,))

        assert {tool_set.options(name).chat_feature for name in tool_set.names()} == {ChatFeature.USER_FILES}
