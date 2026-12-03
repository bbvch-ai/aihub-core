import asyncio
import json
import logging
import os
import socket
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import httpx
from fastapi import FastAPI, Request

from aihub_mods.backend_package import BackendPackage
from aihub_mods.callable_registry import CallableRegistry
from aihub_mods.frontend_archive import FrontendArchive
from aihub_mods.global_mod_client import GlobalModClient
from aihub_mods.global_mod_context import GlobalModContext
from aihub_mods.mod_runtime import ModRuntime
from aihub_mods.mod_selection import ModSelection


class GlobalModRuntime:
    """Each process keeps its startup epoch; supervisors replace it after a committed restart."""

    POLL_SECONDS = 2

    def __init__(self, client: GlobalModClient, runtime: ModRuntime, compatibility: bytes) -> None:
        self.client = client
        self.runtime = runtime
        self.compatibility = json.loads(compatibility)
        self.worker_id = str(uuid4())
        self.instance_id = socket.gethostname()
        self.version = 0
        self.startup_epoch: int | None = None
        self.attempted_version: int | None = None
        self.error: str | None = None
        self.initialized = False
        self.native_ready = False
        self.selected: list[tuple[BackendPackage, ModSelection]] = []
        self.lock = asyncio.Lock()
        self.app: FastAPI | None = None
        self.poller: asyncio.Task[None] | None = None

    @property
    def ready(self) -> bool:
        return self.initialized and self.native_ready and self.error is None

    async def start(self, app: FastAPI) -> None:
        self.app = app
        while not self.initialized:
            await self.refresh()
            if not self.initialized:
                await asyncio.sleep(self.POLL_SECONDS)
        self.poller = asyncio.create_task(self._poll())

    async def _poll(self) -> None:
        while True:
            await asyncio.sleep(self.POLL_SECONDS)
            await self.refresh()

    async def refresh(self) -> None:
        async with self.lock:
            try:
                snapshot = await self.client.snapshot()
                if self.startup_epoch is None:
                    self.startup_epoch = snapshot.startup_epoch
                elif self.startup_epoch != snapshot.startup_epoch:
                    logging.getLogger(__name__).warning("Global mod startup epoch changed; replacing this worker")
                    os._exit(75)
                configuration = snapshot.configuration
                if configuration.version != self.attempted_version:
                    await self._activate(configuration.version, configuration.mods)
            except Exception:
                logging.getLogger(__name__).exception("Could not refresh global mods; retrying on the next poll")
                if not self.initialized:
                    self.error = "Waiting for authoritative global mod configuration. See Open WebUI logs."
            await self.report()

    async def _activate(self, version: int, mods: list[ModSelection]) -> None:
        selected: list[tuple[BackendPackage, ModSelection]] = []
        handlers: dict[str, tuple[Callable[..., Any], ...]] = {}
        failures: list[str] = []
        permanent_failure = False
        for mod in mods:
            if not mod.enabled:
                continue
            try:
                package = await self._package(mod)
                for target, callbacks in package.bind_overrides(self._context(version, mod)).items():
                    handlers[target] = handlers.get(target, ()) + callbacks
                selected.append((package, mod))
            except Exception as error:
                permanent_failure = permanent_failure or not isinstance(
                    error, (httpx.RequestError, httpx.HTTPStatusError)
                )
                failures.append(mod.mod_id)
                logging.getLogger(__name__).exception("Global mod '%s' failed to load", mod.mod_id)
        if not failures or permanent_failure:
            self.attempted_version = version
        self.error = f"Mods failed to load: {', '.join(failures)}. See Open WebUI logs."[:2000] if failures else None
        if failures:
            return
        self.selected, self.version = selected, version
        CallableRegistry.global_handlers = handlers
        self.initialized = True

    async def _package(self, mod: ModSelection) -> BackendPackage:
        content = await self.client.archive("publications", mod.publication)
        manifest = json.loads(FrontendArchive(mod.publication, content).read("publication.json", manifest=True))
        if manifest.get("compatibility") != self.compatibility:
            raise ValueError(f"Reinstall '{mod.mod_id}' for this Open WebUI host")
        revision = manifest["source_revision"]

        async def read_source() -> bytes:
            source = await self.client.archive("sources", revision)
            declared = json.loads(BackendPackage.read_files(source)["mod.json"])
            targets = declared.get("backend_overrides", {})
            expected = {target: CallableRegistry.catalog[target] for target in targets}
            if manifest.get("backend_targets", {}) != expected:
                raise ValueError("Native callable source changed; reinstall the global mod")
            return source

        package = await self.runtime.load_package(revision, mod.mod_id, read_source)
        package.check_targets(manifest.get("backend_targets", {}))
        if package.entry is None or not (package.overrides or package.restart_required):
            raise ValueError("Global mods require backend overrides or startup code")
        return package

    async def mark_ready(self) -> None:
        self.native_ready = True
        await self.report()

    async def report(self) -> None:
        try:
            await self.client.report(
                self.worker_id,
                {
                    "instance_id": self.instance_id,
                    "pid": os.getpid(),
                    "version": self.version,
                    "startup_epoch": self.startup_epoch or 0,
                    "ready": self.ready,
                    "error": self.error,
                },
            )
        except Exception:
            logging.getLogger(__name__).exception("Could not report global mod worker state")

    def handlers(self, request: Request | None = None) -> dict[str, tuple[Callable[..., Any], ...]]:
        handlers: dict[str, tuple[Callable[..., Any], ...]] = {}
        for package, selection in self.selected:
            context = self._context(self.version, selection, request)
            for target, callbacks in package.bind_overrides(context).items():
                handlers[target] = handlers.get(target, ()) + callbacks
        return handlers

    def _context(self, version: int, selection: ModSelection, request: Request | None = None) -> GlobalModContext:
        return GlobalModContext(
            id=f"global:{version}",
            mod_id=selection.mod_id,
            publication=selection.publication,
            settings=selection.model_copy(deep=True).settings,
            app=self.app,
            request=request,
        )

    async def close(self) -> None:
        if self.poller is not None:
            self.poller.cancel()
            await asyncio.gather(self.poller, return_exceptions=True)
        self.native_ready = False
        await self.report()
        CallableRegistry.global_handlers = {}
        await self.client.http.aclose()
