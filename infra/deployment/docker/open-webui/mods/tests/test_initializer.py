import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from aihub_mods.initialize import ModInitializer


class ModInitializerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.compatibility = {"host_protocol": 1, "openwebui": "fixture"}
        self.enterContext(patch.object(Path, "read_bytes", return_value=json.dumps(self.compatibility).encode()))
        self.installed = []
        self.reconciled = 0
        self.fail_install = False
        self.failures_remaining = 0
        self.failure_status = 503
        self.requests = []
        self.sleep = self.enterContext(patch("aihub_mods.initialize.asyncio.sleep", new_callable=AsyncMock))

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.failures_remaining:
            self.failures_remaining -= 1
            if self.failure_status is None:
                raise httpx.ConnectError("Starting", request=request)
            return httpx.Response(self.failure_status, json={"detail": "Starting"})
        self.assertEqual(request.headers["authorization"], "Bearer test-initializer-token")
        path = request.url.path.split("/admin/openwebui-mods/")[1]
        if path == "host":
            return httpx.Response(200, json={"compatibility": self.compatibility})
        if path == "builtins":
            return httpx.Response(200, json=["first-mod", "second-mod"])
        if path == "global/reconcile":
            self.assertEqual(self.installed[-2:], ["first-mod", "second-mod"])
            self.reconciled += 1
            return httpx.Response(200, json={"restart_required": False})
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.content, b"")
        if self.fail_install:
            return httpx.Response(422, json={"detail": "Compilation failed"})
        self.installed.append(path.split("/")[1])
        return httpx.Response(200, json={})

    async def run_initializer(self) -> None:
        initializer = ModInitializer("http://sysadmin/api/v1", "test-initializer-token")
        await initializer.http.aclose()
        initializer.http = httpx.AsyncClient(
            base_url="http://sysadmin/api/v1/",
            headers={"Authorization": "Bearer test-initializer-token"},
            transport=httpx.MockTransport(self.respond),
        )
        await initializer.run()

    async def test_initialization_installs_all_builtins_before_reconciling(self) -> None:
        await self.run_initializer()
        self.assertEqual(self.installed, ["first-mod", "second-mod"])
        self.assertEqual(self.reconciled, 1)

    async def test_failed_install_stops_initialization_and_retry_recovers(self) -> None:
        self.fail_install = True
        with self.assertRaisesRegex(RuntimeError, "HTTP 422"):
            await self.run_initializer()
        self.assertEqual(self.reconciled, 0)
        self.sleep.assert_not_awaited()
        self.fail_install = False
        await self.run_initializer()
        self.assertEqual(self.reconciled, 1)

    async def test_transient_startup_failures_retry_before_installing(self) -> None:
        for status in (None, 429, 503):
            with self.subTest(status=status):
                self.failure_status = status
                self.failures_remaining = 2
                self.sleep.reset_mock()
                await self.run_initializer()
                self.assertEqual([call.args[0] for call in self.sleep.await_args_list], [1, 2])
                self.assertEqual(self.installed[-2:], ["first-mod", "second-mod"])

    async def test_exhausted_transient_retries_exit_without_installing(self) -> None:
        self.failures_remaining = 100
        with self.assertRaisesRegex(RuntimeError, "HTTP 503"):
            await self.run_initializer()
        self.assertEqual(len(self.requests), len(ModInitializer.RETRY_DELAYS) + 1)
        self.assertEqual([call.args[0] for call in self.sleep.await_args_list], list(ModInitializer.RETRY_DELAYS))
        self.assertEqual(self.installed, [])
        self.assertEqual(self.reconciled, 0)

    async def test_invalid_credentials_and_configuration_are_not_retried(self) -> None:
        for status in (401, 403, 409, 422):
            with self.subTest(status=status):
                self.failure_status = status
                self.failures_remaining = 100
                self.requests.clear()
                with self.assertRaisesRegex(RuntimeError, f"HTTP {status}"):
                    await self.run_initializer()
                self.assertEqual(len(self.requests), 1)
                self.sleep.assert_not_awaited()
        self.assertEqual(self.installed, [])
        self.assertEqual(self.reconciled, 0)

    async def test_mismatched_host_never_installs_or_reconciles(self) -> None:
        self.compatibility["source_commit"] = "0" * 40
        with self.assertRaisesRegex(RuntimeError, "differs"):
            await self.run_initializer()
        self.assertEqual(self.installed, [])
        self.assertEqual(self.reconciled, 0)
