import asyncio
import hashlib
import json
import logging
from typing import ClassVar

from fastapi import HTTPException
from mypy_boto3_s3 import S3Client
from redis.asyncio import Redis
from redis.exceptions import RedisError
from starlette.concurrency import run_in_threadpool
from swiss_ai_hub.core.infrastructure.openwebui import (
    OpenWebuiModActivation,
    OpenWebuiModConfiguration,
    OpenWebuiModHost,
    OpenWebuiModPackage,
    OpenWebuiModPublication,
    OpenWebuiModResolvedConfiguration,
    OpenWebuiModSelection,
    OpenWebuiModStore,
)
from swiss_ai_hub.core.persistence.openwebui import OpenWebuiModEntity, OpenWebuiModGlobalEntity

from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.dto.openwebui_mod_commit_result import OpenWebuiModCommitResult
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.dto.openwebui_mod_committed_state import (
    OpenWebuiModCommittedState,
)
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.dto.openwebui_mod_global_state import OpenWebuiModGlobalState
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_service import OpenWebuiModService
from swiss_ai_hub.sysadmin_api.routes.openwebui_mods.openwebui_mod_workers import OpenWebuiModWorkers


class OpenWebuiModGlobalService:
    NOTIFY_TIMEOUT_SECONDS: ClassVar[float] = 1.0

    @staticmethod
    def _plain(configuration: OpenWebuiModResolvedConfiguration) -> OpenWebuiModConfiguration:
        return OpenWebuiModConfiguration(
            version=configuration.version,
            mods=[
                OpenWebuiModSelection(**mod.model_dump(exclude={"publication", "has_backend"}))
                for mod in configuration.mods
            ],
        )

    @classmethod
    async def _state(cls, stored: OpenWebuiModGlobalEntity, redis: Redis) -> OpenWebuiModGlobalState:
        desired = OpenWebuiModResolvedConfiguration.model_validate_json(stored.desired_json)
        committed = OpenWebuiModResolvedConfiguration.model_validate_json(stored.committed_json)
        return OpenWebuiModGlobalState(
            configuration=cls._plain(desired),
            committed_version=committed.version,
            startup_epoch=stored.startup_epoch,
            restart_required=desired.version != committed.version,
            workers=await OpenWebuiModWorkers.list(redis),
        )

    @classmethod
    async def get(cls, redis: Redis) -> OpenWebuiModGlobalState:
        return await cls._state(await run_in_threadpool(OpenWebuiModGlobalEntity.current), redis)

    @staticmethod
    async def committed() -> OpenWebuiModCommittedState:
        stored = await run_in_threadpool(OpenWebuiModGlobalEntity.current)
        return OpenWebuiModCommittedState(
            configuration=OpenWebuiModResolvedConfiguration.model_validate_json(stored.committed_json),
            startup_epoch=stored.startup_epoch,
        )

    @classmethod
    async def replace(
        cls, configuration: OpenWebuiModConfiguration, storage: S3Client, redis: Redis
    ) -> OpenWebuiModGlobalState:
        stored = await run_in_threadpool(OpenWebuiModGlobalEntity.current)
        desired = OpenWebuiModResolvedConfiguration.model_validate_json(stored.desired_json)
        if configuration.version != desired.version:
            raise HTTPException(409, "Global mod settings changed; reload before saving.")
        prepared, signature = await cls._prepare(configuration, stored, storage)
        return await cls._save(stored, prepared, signature, redis)

    @classmethod
    async def _prepare(
        cls,
        configuration: OpenWebuiModConfiguration,
        stored: OpenWebuiModGlobalEntity,
        storage: S3Client,
        refresh: set[str] | None = None,
    ) -> tuple[OpenWebuiModResolvedConfiguration, str]:
        snapshots = [
            OpenWebuiModResolvedConfiguration.model_validate_json(value)
            for value in (stored.committed_json, stored.desired_json)
        ]
        pinned = {mod.mod_id: mod for snapshot in snapshots for mod in snapshot.mods}
        validated = {(mod.mod_id, mod.publication) for snapshot in snapshots for mod in snapshot.mods if mod.enabled}
        store, host, mods, startup = OpenWebuiModStore(storage), None, [], []
        for selection in configuration.mods:
            previous = pinned.get(selection.mod_id) if not refresh or selection.mod_id not in refresh else None
            if previous is not None and not selection.enabled:
                mods.append(previous.model_copy(update=selection.model_dump()))
                continue
            revision = await cls._publication(selection.mod_id, previous)
            activation, source, publication = await cls._load(selection, revision, store)
            if selection.enabled and (selection.mod_id, revision) not in validated:
                host = host or await OpenWebuiModService.get_host()
                await cls._validate_for_host(selection.mod_id, source, publication, host)
            mods.append(activation)
            if selection.enabled and source.manifest.global_only:
                startup.append({**activation.model_dump(), "source_revision": source.revision})
        signature = hashlib.sha256(json.dumps(startup, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return OpenWebuiModResolvedConfiguration(version=configuration.version, mods=mods), signature

    @staticmethod
    async def _publication(mod_id: str, previous: OpenWebuiModActivation | None) -> str:
        if previous is not None:
            return previous.publication
        installed = await run_in_threadpool(OpenWebuiModEntity.find_mod, mod_id)
        if installed is None:
            raise HTTPException(422, f"Unknown mod '{mod_id}'.")
        return installed.publication

    @staticmethod
    async def _load(
        selection: OpenWebuiModSelection, revision: str, store: OpenWebuiModStore
    ) -> tuple[OpenWebuiModActivation, OpenWebuiModPackage, OpenWebuiModPublication]:
        publication = await run_in_threadpool(OpenWebuiModPublication.from_zip, await store.read_publication(revision))
        source = await run_in_threadpool(
            OpenWebuiModPackage.from_zip, await store.read_archive(publication.manifest.source_revision)
        )
        if source.manifest.id != selection.mod_id:
            raise HTTPException(409, "Stored global mod publication belongs to a different mod.")
        if selection.enabled and not source.manifest.supports_global:
            raise HTTPException(422, f"Mod '{selection.mod_id}' has no global backend handlers or startup hook.")
        activation = OpenWebuiModActivation(
            **selection.model_dump(), publication=revision, has_backend=source.manifest.backend is not None
        )
        return activation, source, publication

    @staticmethod
    async def _validate_for_host(
        mod_id: str, source: OpenWebuiModPackage, publication: OpenWebuiModPublication, host: OpenWebuiModHost
    ) -> None:
        try:
            await run_in_threadpool(
                publication.validate_for_host, source, host.compatibility, host.components, host.callables
            )
        except ValueError as error:
            raise HTTPException(409, f"Reinstall '{mod_id}' for this Open WebUI host: {error}") from error

    @classmethod
    async def _save(
        cls,
        stored: OpenWebuiModGlobalEntity,
        prepared: OpenWebuiModResolvedConfiguration,
        signature: str,
        redis: Redis,
    ) -> OpenWebuiModGlobalState:
        updated = prepared.model_copy(update={"version": prepared.version + 1})
        saved = await run_in_threadpool(OpenWebuiModGlobalEntity.replace, stored, updated.model_dump_json(), signature)
        if saved is None:
            raise HTTPException(409, "Global mod settings or activation changed; reload before saving.")
        if saved.committed_json != stored.committed_json:
            await cls._notify(redis)
        return await cls._state(saved, redis)

    @classmethod
    async def _notify(cls, redis: Redis) -> None:
        """Periodic state fetches let workers recover from missed notifications."""
        try:
            async with asyncio.timeout(cls.NOTIFY_TIMEOUT_SECONDS):
                await redis.publish("openwebui:mods:changed", "changed")
        except (RedisError, TimeoutError):
            logging.getLogger(__name__).warning("Could not notify Open WebUI workers of committed mods", exc_info=True)

    @classmethod
    async def reconcile(cls, storage: S3Client, redis: Redis, *, mod_id: str | None = None) -> OpenWebuiModGlobalState:
        stored = await run_in_threadpool(OpenWebuiModGlobalEntity.current)
        desired = OpenWebuiModResolvedConfiguration.model_validate_json(stored.desired_json)
        refresh = {mod.mod_id for mod in desired.mods if mod_id is None or mod.mod_id == mod_id}
        if not refresh:
            return await cls._state(stored, redis)
        prepared, signature = await cls._prepare(cls._plain(desired), stored, storage, refresh)
        if prepared == desired:
            return await cls._state(stored, redis)
        return await cls._save(stored, prepared, signature, redis)

    @classmethod
    async def restart(cls, version: int, redis: Redis) -> OpenWebuiModCommitResult:
        stored = await run_in_threadpool(OpenWebuiModGlobalEntity.current)
        desired = OpenWebuiModResolvedConfiguration.model_validate_json(stored.desired_json)
        if desired.version != version:
            raise HTTPException(409, "Global mod settings changed; reload before restarting.")
        if stored.desired_json != stored.committed_json:
            activated = await run_in_threadpool(OpenWebuiModGlobalEntity.activate, stored)
            stored = activated or await run_in_threadpool(OpenWebuiModGlobalEntity.current)
            committed = OpenWebuiModResolvedConfiguration.model_validate_json(stored.committed_json)
            if committed.version != version or stored.desired_json != stored.committed_json:
                raise HTTPException(409, "Global mod settings changed; reload before restarting.")
        await cls._notify(redis)
        return OpenWebuiModCommitResult(version=version, startup_epoch=stored.startup_epoch)
