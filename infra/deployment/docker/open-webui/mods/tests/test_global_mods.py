import asyncio
import hashlib
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import AsyncMock, Mock, patch
from zipfile import ZipFile

import httpx
from aihub_mods.callable_registry import CallableRegistry
from aihub_mods.global_mod_configuration import GlobalModConfiguration
from aihub_mods.global_mod_snapshot import GlobalModSnapshot
from aihub_mods.hub_client import HubClient
from aihub_mods.mod_host import ModHost
from aihub_mods.mod_selection import ModSelection
from fastapi import FastAPI, HTTPException


class WorkerExit(BaseException):
    pass


class Subscription:
    def __init__(self, acknowledge: bool) -> None:
        self.acknowledge = acknowledge
        self.messages = asyncio.Queue()
        self.closed = False

    async def aclose(self):
        self.closed = True

    async def subscribe(self, channel):
        if self.acknowledge:
            self.messages.put_nowait({"type": "subscribe", "channel": channel})

    async def listen(self):
        while True:
            message = await self.messages.get()
            if isinstance(message, Exception):
                raise message
            yield message


class GlobalModTests(unittest.IsolatedAsyncioTestCase):
    TARGET = "open_webui.fixture:operation"
    FINGERPRINT: ClassVar[dict[str, str]] = {"source_sha256": "a" * 64}

    def setUp(self) -> None:
        self.compatibility = b'{"host_protocol":1,"openwebui":"fixture"}'
        self.snapshot = GlobalModSnapshot(configuration=GlobalModConfiguration(), startup_epoch=0)
        self.archives: dict[str, bytes] = {}
        self.reports: dict[str, dict] = {}
        self.requests: list[str] = []
        self.unavailable = False
        self.report_unavailable = False
        self.acknowledge = True
        self.subscriptions: list[Subscription] = []
        self.redis = SimpleNamespace(initialize=AsyncMock(), pubsub=self.subscribe, aclose=AsyncMock())
        self.redis_factory = Mock(return_value=self.redis)
        self.enterContext(
            patch.dict("sys.modules", {"open_webui.utils.redis": SimpleNamespace(get_redis_client=self.redis_factory)})
        )
        self.enterContext(patch.dict(CallableRegistry.catalog, {self.TARGET: self.FINGERPRINT}))
        self.enterContext(patch.object(CallableRegistry, "global_handlers", {}))

    def subscribe(self) -> Subscription:
        subscription = Subscription(self.acknowledge)
        self.subscriptions.append(subscription)
        return subscription

    def notify(self, **message) -> None:
        for subscription in self.subscriptions:
            if not subscription.closed:
                subscription.messages.put_nowait({"type": "message", "data": "changed", **message})

    @staticmethod
    async def until(predicate) -> None:
        async with asyncio.timeout(1):
            while not predicate():
                await asyncio.sleep(0.001)

    def transport(self, request: httpx.Request) -> httpx.Response:
        self.assertEqual(request.headers["Authorization"], "Bearer fixture-token")
        path = request.url.path.removeprefix("/api/v1/internal/openwebui-mods/")
        self.requests.append(path)
        if path.startswith("workers/"):
            if self.report_unavailable:
                return httpx.Response(503)
            self.reports[path.removeprefix("workers/")] = json.loads(request.content)
            return httpx.Response(204)
        if self.unavailable:
            return httpx.Response(503)
        if path == "global":
            return httpx.Response(200, json=self.snapshot.model_dump())
        if path in self.archives:
            return httpx.Response(200, content=self.archives[path], headers={"Content-Type": "application/zip"})
        return httpx.Response(404)

    async def host(self) -> ModHost:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        host = ModHost(HubClient("http://hub", "key", "secret"), self.compatibility, Path(temporary.name))
        client = host.global_runtime.client
        await client.http.aclose()
        client.http = httpx.AsyncClient(
            base_url="http://sysadmin/api/v1/internal/openwebui-mods/",
            headers={"Authorization": "Bearer fixture-token"},
            transport=httpx.MockTransport(self.transport),
        )
        host.global_runtime.RECONCILE_SECONDS = 0.01
        host.global_runtime.RETRY_SECONDS = 0.01
        host.global_runtime.HEARTBEAT_SECONDS = 0.01

        async def close() -> None:
            if not client.http.is_closed:
                await host.global_runtime.close()
            await host.runtime.close()
            await host.client.http.aclose()

        self.addAsyncCleanup(close)
        return host

    @staticmethod
    def archive(files: dict[str, str]) -> bytes:
        content = BytesIO()
        with ZipFile(content, "w") as archive:
            for path, value in files.items():
                archive.writestr(path, value)
        return content.getvalue()

    def stage(self, *, code: str | None = None, compatibility: dict | None = None) -> ModSelection:
        source = self.archive(
            {
                "mod.json": json.dumps(
                    {
                        "format": 1,
                        "id": "global-fixture",
                        "backend": "backend.py",
                        "backend_overrides": {self.TARGET: "operation"},
                    }
                ),
                "backend.py": code
                or (
                    "def operation(next, context, /):\n"
                    "    context.state['calls'] = context.state.get('calls', 0) + 1\n"
                    "    return [context.settings['label'], context.state['calls'], context.scope]\n"
                ),
            }
        )
        revision = hashlib.sha256(source).hexdigest()
        publication = self.archive(
            {
                "publication.json": json.dumps(
                    {
                        "format": 1,
                        "source_revision": revision,
                        "compatibility": compatibility or json.loads(self.compatibility),
                        "frontend": None,
                        "replacements": {},
                        "backend_targets": {self.TARGET: self.FINGERPRINT},
                    }
                )
            }
        )
        published = hashlib.sha256(publication).hexdigest()
        self.archives[f"archives/sources/{revision}"] = source
        self.archives[f"archives/publications/{published}"] = publication
        return ModSelection(
            mod_id="global-fixture",
            publication=published,
            has_backend=True,
            enabled=True,
            settings={"label": "Global"},
        )

    def commit(self, mods: list[ModSelection], *, epoch: int = 0) -> None:
        self.snapshot = GlobalModSnapshot(
            configuration=GlobalModConfiguration(version=self.snapshot.configuration.version + 1, mods=mods),
            startup_epoch=epoch,
        )

    def test_configuration_budget_excludes_server_resolved_archive_metadata(self) -> None:
        mods = [
            ModSelection(
                mod_id=f"fixture-{index}",
                publication="a" * 64,
                has_backend=True,
                enabled=False,
                settings={"value": "x" * 930},
            )
            for index in range(64)
        ]
        plain = [mod.model_dump(exclude={"publication", "has_backend"}) for mod in mods]
        self.assertLess(len(json.dumps(plain).encode()), 64 * 1024)
        configuration = GlobalModConfiguration(mods=mods)
        self.assertGreater(len(configuration.model_dump_json().encode()), 64 * 1024)
        self.assertEqual(GlobalModConfiguration.model_validate_json(configuration.model_dump_json()), configuration)
        oversized = [mod.model_copy(update={"settings": {"value": "x" * 1024}}) for mod in mods]
        with self.assertRaisesRegex(ValueError, "64 KiB"):
            GlobalModConfiguration(mods=oversized)

    async def test_independent_hosts_load_same_commit_with_unique_worker_reports(self) -> None:
        self.commit([self.stage()])
        hosts = [await self.host(), await self.host()]
        for host in hosts:
            await host.global_runtime.start(FastAPI())
            await host.global_runtime.mark_ready()
            self.assertTrue(host.global_runtime.ready)
            self.assertEqual(host.global_runtime.version, 1)
            self.assertEqual(host.global_runtime.handlers()[self.TARGET][0](lambda: None), ["Global", 1, "global"])
        self.assertEqual(len(self.reports), 2)
        self.assertTrue(all(state["ready"] for state in self.reports.values()))
        source_reads = [path for path in self.requests if path.startswith("archives/sources/")]
        self.assertEqual(len(source_reads), 2)

    async def test_push_refreshes_every_worker_from_authority_without_periodic_fetches(self) -> None:
        runtimes = [(await self.host()).global_runtime for _ in range(3)]
        for runtime in runtimes:
            runtime.RECONCILE_SECONDS = 60
            await runtime.start(FastAPI())
            await runtime.mark_ready()
        await self.until(lambda: self.requests.count("global") == 6)
        self.requests.clear()
        await asyncio.sleep(0.04)
        self.assertNotIn("global", self.requests)
        self.assertGreaterEqual(len(self.requests), 3, "Idle workers must still send heartbeats")
        self.commit([self.stage()])
        self.notify(data='{"version":999,"startup_epoch":999}')
        await self.until(lambda: all(runtime.version == 1 for runtime in runtimes))
        self.assertEqual(self.requests.count("global"), 3)
        self.assertTrue(all(runtime.startup_epoch == 0 for runtime in runtimes))
        self.redis_factory.assert_called_with(async_mode=True)

    async def test_subscribe_acknowledgement_fetches_changes_missed_during_startup(self) -> None:
        self.acknowledge = False
        runtime = (await self.host()).global_runtime
        runtime.RECONCILE_SECONDS = 60
        await runtime.start(FastAPI())
        await self.until(lambda: bool(self.subscriptions))
        self.commit([])
        self.notify(type="subscribe")
        await self.until(lambda: runtime.version == 1)
        self.assertEqual(self.requests.count("global"), 2)

    async def test_notification_during_fetch_remains_pending(self) -> None:
        runtime = (await self.host()).global_runtime
        runtime.RECONCILE_SECONDS = 60
        await runtime.start(FastAPI())
        await self.until(lambda: self.requests.count("global") == 2)
        fetched, release = asyncio.Event(), asyncio.Event()
        original = runtime.client.snapshot

        async def delayed_snapshot():
            snapshot = await original()
            if not fetched.is_set():
                fetched.set()
                await release.wait()
            return snapshot

        with patch.object(runtime.client, "snapshot", side_effect=delayed_snapshot):
            self.commit([])
            self.notify()
            await asyncio.wait_for(fetched.wait(), 1)
            self.commit([])
            self.notify()
            release.set()
            await self.until(lambda: runtime.version == 2)
        self.assertEqual(self.requests.count("global"), 4)

    async def test_reconnect_refreshes_without_another_publication_and_closes_only_subscription(self) -> None:
        runtime = (await self.host()).global_runtime
        runtime.RECONCILE_SECONDS = 60
        await runtime.start(FastAPI())
        await self.until(lambda: self.requests.count("global") == 2)
        first = self.subscriptions[0]
        self.commit([])
        first.messages.put_nowait(ConnectionError("fixture disconnect"))
        await self.until(lambda: runtime.version == 1)
        self.assertTrue(first.closed)
        self.assertEqual(len(self.subscriptions), 2)
        await runtime.close()
        self.assertTrue(all(subscription.closed for subscription in self.subscriptions))
        self.assertTrue(all(task.done() for task in runtime.tasks))
        self.redis.aclose.assert_not_awaited()

    async def test_missing_notification_recovers_on_slow_reconciliation(self) -> None:
        runtime = (await self.host()).global_runtime
        runtime.RECONCILE_SECONDS = 0.04
        await runtime.start(FastAPI())
        await self.until(lambda: self.requests.count("global") == 2)
        self.commit([])
        await self.until(lambda: runtime.version == 1)
        self.assertEqual(self.requests.count("global"), 3)

    async def test_cancelled_cold_start_finishes_when_subscription_cleanup_fails(self) -> None:
        self.unavailable = True
        host = await self.host()
        app = FastAPI()
        host.install(app, lambda: None)

        async def start():
            async with app.router.lifespan_context(app):
                self.fail("Unavailable authority must block startup")

        task = asyncio.create_task(start())
        try:
            await self.until(lambda: bool(self.subscriptions) and host.global_runtime.retry)
            with patch.object(self.subscriptions[0], "aclose", side_effect=ConnectionError("cleanup failed")) as close:
                task.cancel()
                done, _ = await asyncio.wait({task}, timeout=1)
                self.assertIn(task, done, "Subscription cleanup must not swallow startup cancellation")
                with self.assertRaises(asyncio.CancelledError):
                    await task
                close.assert_awaited_once()
            self.assertTrue(all(background.done() for background in host.global_runtime.tasks))
            self.assertTrue(host.global_runtime.client.http.is_closed)
            self.redis.aclose.assert_not_awaited()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_archive_outage_retries_promptly_without_another_notification(self) -> None:
        selection = self.stage()
        runtime = (await self.host()).global_runtime
        runtime.RECONCILE_SECONDS = 60
        await runtime.start(FastAPI())
        await self.until(lambda: self.requests.count("global") == 2)
        self.commit([selection])
        with patch.object(runtime.client, "archive", side_effect=httpx.ConnectError("offline")):
            self.notify()
            await self.until(lambda: runtime.error is not None)
            self.assertEqual(runtime.version, 0)
        await self.until(lambda: runtime.version == 1)
        self.assertIsNone(runtime.error)

    async def test_live_changes_preserve_admitted_work_and_fresh_request_state(self) -> None:
        selection = self.stage()
        self.commit([selection])
        runtime = (await self.host()).global_runtime
        await runtime.start(FastAPI())
        self.assertFalse(self.reports[runtime.worker_id]["ready"])
        await runtime.mark_ready()
        first, second = runtime.handlers(), runtime.handlers()
        self.assertEqual(first[self.TARGET][0](lambda: None), ["Global", 1, "global"])
        self.assertEqual(second[self.TARGET][0](lambda: None), ["Global", 1, "global"])
        self.commit([selection.model_copy(update={"settings": {"label": "New"}})])
        await runtime.refresh()
        self.assertEqual(runtime.handlers()[self.TARGET][0](lambda: None), ["New", 1, "global"])
        self.assertEqual(first[self.TARGET][0](lambda: None), ["Global", 2, "global"])
        self.assertEqual(sum(path.startswith("archives/sources/") for path in self.requests), 1)

    async def test_epoch_change_exits_only_current_worker_and_replacement_does_not_loop(self) -> None:
        runtime = (await self.host()).global_runtime
        await runtime.start(FastAPI())
        with patch("aihub_mods.global_mod_runtime.os._exit", side_effect=WorkerExit) as exit_worker:
            await runtime.refresh()
            exit_worker.assert_not_called()
            self.commit([], epoch=1)
            with self.assertRaises(WorkerExit):
                await runtime.refresh()
            exit_worker.assert_called_once_with(75)
            self.assertEqual(runtime.startup_epoch, 0)
            replacement = (await self.host()).global_runtime
            await replacement.start(FastAPI())
            await replacement.refresh()
            self.assertEqual(replacement.startup_epoch, 1)
            exit_worker.assert_called_once()
        await runtime.close()

    async def test_failed_import_blocks_startup_and_recovers_after_disable_without_reimport(self) -> None:
        self.commit([self.stage(code="raise RuntimeError('broken global mod')")])
        host = await self.host()
        runtime = host.global_runtime
        runtime.RECONCILE_SECONDS = 60
        with patch.object(host.runtime, "load_package", wraps=host.runtime.load_package) as load:
            task = asyncio.create_task(runtime.start(FastAPI()))
            try:
                for _ in range(100):
                    if runtime.attempted_version == 1:
                        break
                    await asyncio.sleep(0.01)
                self.assertFalse(task.done())
                self.assertFalse(runtime.ready)
                self.assertIn("failed to load", self.reports[runtime.worker_id]["error"])
                await runtime.refresh()
                self.assertEqual(load.await_count, 1)
                self.commit([])
                self.notify()
                await asyncio.wait_for(task, 1)
                await runtime.mark_ready()
                self.assertTrue(runtime.ready)
                self.assertEqual(runtime.version, 2)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_running_host_retains_state_but_cold_host_waits_during_authority_outage(self) -> None:
        self.commit([self.stage()])
        running = (await self.host()).global_runtime
        await running.start(FastAPI())
        await running.mark_ready()
        self.unavailable = True
        await running.refresh()
        self.assertTrue(running.ready)
        self.assertEqual(running.version, 1)
        cold = (await self.host()).global_runtime
        task = asyncio.create_task(cold.start(FastAPI()))
        try:
            await asyncio.sleep(0.03)
            self.assertFalse(task.done())
            self.assertFalse(cold.initialized)
            self.unavailable = False
            await asyncio.wait_for(task, 1)
            self.assertEqual(cold.version, 1)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_archive_outage_retries_same_version(self) -> None:
        self.commit([self.stage()])
        host = await self.host()
        runtime = host.global_runtime
        with patch.object(runtime.client, "archive", side_effect=httpx.ConnectError("offline")):
            await runtime.refresh()
            self.assertFalse(runtime.initialized)
            self.assertIsNone(runtime.attempted_version)
        await runtime.refresh()
        self.assertTrue(runtime.initialized)
        self.assertEqual(runtime.version, 1)

    async def test_import_http_errors_do_not_retry_the_same_version(self) -> None:
        for failure in (
            "httpx.ConnectError('import side effect failed')",
            "httpx.HTTPStatusError('import side effect failed', request=httpx.Request('GET', 'http://fixture'), response=httpx.Response(503))",
        ):
            with self.subTest(failure=failure):
                self.commit([self.stage(code=f"import httpx\nraise {failure}")])
                host = await self.host()
                runtime = host.global_runtime
                with patch.object(host.runtime, "load_package", wraps=host.runtime.load_package) as load:
                    await runtime.refresh()
                    await runtime.refresh()
                    self.assertEqual(load.await_count, 1)
                self.assertFalse(runtime.initialized)
                self.assertEqual(runtime.attempted_version, self.snapshot.configuration.version)
                self.assertIn("failed to load", runtime.error)

    async def test_permanent_failure_stops_retries_despite_another_mod_outage(self) -> None:
        selection = self.stage()
        self.commit([selection, selection.model_copy(update={"mod_id": "transient-fixture"})])
        runtime = (await self.host()).global_runtime
        with patch.object(
            runtime,
            "_package",
            side_effect=[
                RuntimeError("broken global mod"),
                httpx.ConnectError("temporary archive outage"),
            ],
        ) as load:
            await runtime.refresh()
            await runtime.refresh()
        self.assertEqual(load.await_count, 2)
        self.assertEqual(runtime.attempted_version, 1)
        self.assertFalse(runtime.initialized)
        self.assertIn("failed to load", runtime.error)

    async def test_failed_hot_activation_preserves_previous_handlers_and_is_unready(self) -> None:
        self.commit([self.stage()])
        runtime = (await self.host()).global_runtime
        await runtime.start(FastAPI())
        await runtime.mark_ready()
        self.commit([self.stage(code="raise RuntimeError('failed replacement')")])
        await runtime.refresh()
        self.assertFalse(runtime.ready)
        self.assertEqual(runtime.version, 1)
        self.assertEqual(runtime.handlers()[self.TARGET][0](lambda: None), ["Global", 1, "global"])
        self.commit([])
        await runtime.refresh()
        self.assertTrue(runtime.ready)
        self.assertEqual(runtime.handlers(), {})

    async def test_failed_binding_preserves_previous_selection_and_reported_version(self) -> None:
        self.commit([self.stage()])
        runtime = (await self.host()).global_runtime
        await runtime.refresh()
        await runtime.mark_ready()
        previous = runtime.selected
        self.commit(
            [
                self.stage(
                    code=(
                        "calls = 0\n"
                        "def __getattr__(name):\n"
                        "    global calls\n"
                        "    if name == 'operation':\n"
                        "        calls += 1\n"
                        "        if calls == 1:\n"
                        "            return lambda next, context: 'replacement'\n"
                        "    raise AttributeError(name)\n"
                    )
                )
            ]
        )
        await runtime.refresh()
        self.assertFalse(runtime.ready)
        self.assertIs(runtime.selected, previous)
        self.assertEqual(runtime.version, 1)
        self.assertEqual(runtime.attempted_version, 2)
        self.assertEqual(runtime.handlers()[self.TARGET][0](lambda: None), ["Global", 1, "global"])
        self.assertEqual(CallableRegistry.global_handlers[self.TARGET][0](lambda: None), ["Global", 1, "global"])
        self.assertFalse(self.reports[runtime.worker_id]["ready"])
        self.assertEqual(self.reports[runtime.worker_id]["version"], 1)
        self.assertIn("failed to load", self.reports[runtime.worker_id]["error"])

    async def test_hash_limits_and_invalid_revisions_are_rejected(self) -> None:
        runtime = (await self.host()).global_runtime
        self.archives[f"archives/sources/{'a' * 64}"] = b"tampered"
        with self.assertRaisesRegex(ValueError, "integrity"):
            await runtime.client.archive("sources", "a" * 64)
        with self.assertRaisesRegex(ValueError, "revision"):
            await runtime.client.archive("sources", "../invalid")
        with patch.object(runtime.client, "MAX_ARCHIVE_BYTES", 1), self.assertRaisesRegex(ValueError, "size"):
            await runtime.client.archive("sources", "a" * 64)

    async def test_compatibility_and_native_target_drift_prevent_import(self) -> None:
        for compatibility, drift in [({"host_protocol": 999}, False), (None, True)]:
            self.commit([self.stage(compatibility=compatibility)])
            host = await self.host()
            if drift:
                self.enterContext(patch.dict(CallableRegistry.catalog, {self.TARGET: {"source_sha256": "b" * 64}}))
            with patch("aihub_mods.backend_package.BackendPackage._import") as imported:
                await host.global_runtime.refresh()
                imported.assert_not_called()
                self.assertFalse(host.global_runtime.initialized)
                self.assertIsNotNone(host.global_runtime.error)

    async def test_cached_source_rejects_a_different_mod_identity(self) -> None:
        selection = self.stage()
        self.commit([selection])
        runtime = (await self.host()).global_runtime
        await runtime.refresh()
        await runtime.mark_ready()
        self.commit([selection.model_copy(update={"mod_id": "other-fixture"})])
        await runtime.refresh()
        self.assertFalse(runtime.ready)
        self.assertEqual(runtime.version, 1)
        self.assertEqual(runtime.selected[0][1].mod_id, selection.mod_id)
        self.assertIn("failed to load", runtime.error)

    async def test_status_outage_does_not_gate_readiness(self) -> None:
        self.report_unavailable = True
        runtime = (await self.host()).global_runtime
        await runtime.start(FastAPI())
        await runtime.mark_ready()
        self.assertTrue(runtime.ready)
        self.report_unavailable = False
        await runtime.refresh()
        self.assertTrue(self.reports[runtime.worker_id]["ready"])

    async def test_readiness_combines_global_state_with_native_database_probe(self) -> None:
        app = FastAPI()
        native = AsyncMock(return_value={"status": True})

        @app.get("/ready")
        async def native_ready():
            return await native()

        host = await self.host()
        host.install(app, lambda: None)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://host") as client:
            self.assertEqual((await client.get("/_aihub/mods/ready")).status_code, 503)
            native.assert_not_awaited()
            async with app.router.lifespan_context(app):
                self.assertEqual((await client.get("/_aihub/mods/ready")).status_code, 200)
                native.side_effect = HTTPException(503, "Database not ready")
                self.assertEqual((await client.get("/_aihub/mods/ready")).status_code, 503)

    async def test_native_startup_failure_reports_error_and_never_ready(self) -> None:
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def broken_lifespan(app):
            raise RuntimeError("startup override failed")
            yield

        app = FastAPI(lifespan=broken_lifespan)
        host = await self.host()
        host.install(app, lambda: None)
        with self.assertRaisesRegex(RuntimeError, "startup override failed"):
            async with app.router.lifespan_context(app):
                self.fail("Failed startup must not serve traffic")
        report = self.reports[host.global_runtime.worker_id]
        self.assertFalse(report["ready"])
        self.assertIn("lifespan failed", report["error"])
