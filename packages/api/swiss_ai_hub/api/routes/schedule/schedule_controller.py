from collections.abc import Callable
from typing import Annotated, Any, Self

from fastapi import Depends, Path, Query, Security, status
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.persistence import ScheduleKind
from swiss_ai_hub.core.routes import TenantScopedController

from swiss_ai_hub.api.i18n.api_locale_string import ApiLocaleString
from swiss_ai_hub.api.i18n.dependencies.use_locale import use_locale
from swiss_ai_hub.api.routes.schedule.dto.schedule_capabilities_dto import ScheduleCapabilitiesDTO
from swiss_ai_hub.api.routes.schedule.dto.schedule_create_request import ScheduleCreateRequest
from swiss_ai_hub.api.routes.schedule.dto.schedule_dto import ScheduleDTO
from swiss_ai_hub.api.routes.schedule.dto.schedule_preview_dto import SchedulePreviewDTO
from swiss_ai_hub.api.routes.schedule.dto.schedule_preview_request import SchedulePreviewRequest
from swiss_ai_hub.api.routes.schedule.dto.schedule_target_dto import ScheduleTargetDTO
from swiss_ai_hub.api.routes.schedule.dto.schedule_update_request import ScheduleUpdateRequest
from swiss_ai_hub.api.routes.schedule.schedule_service import ScheduleService

_SCHEDULE_ROUTE = "/{schedule_id}"
_ScheduleId = Annotated[str, Path(description="The schedule's id.")]


class ScheduleController(TenantScopedController):
    """Schedules: cron-timed runs of agent profiles, managed on their own page.

    Every route needs `aihub.user.service.schedule`, the rule for personal schedules (#2656), which admins grant per
    role; `aihub.admin.service.schedule` implies it. What a caller may do with each schedule (system schedules need
    the admin rule and admin access to the target profile, #2655) is decided in `ScheduleAccess`, because no path
    parameter names the profile, so it cannot be a route guard.
    """

    name = ApiLocaleString.from_i18n_path("api.controllers.schedule.name")
    description = ApiLocaleString.from_i18n_path("api.controllers.schedule.description")
    icon = "mdi:calendar-clock"
    suite_visibility_permission = AccessChecker.service_user_rule("schedule")

    def __init__(self, *, auth: AuthHandler, route: str = "/schedules", **kwargs: Any) -> None:
        super().__init__(auth=auth, route=route, **kwargs)

    def _scheduler(self) -> Callable[..., UserIdentity]:
        return self.user_with_permission(AccessChecker.service_user_rule(self.service_name))

    def get_schedule_targets(self, route: str = "/targets") -> Self:
        @self.router.get(route, tags=self.tags, response_model=list[ScheduleTargetDTO])
        async def get_schedule_targets(
            user: Annotated[UserIdentity, Security(self._scheduler())],
            t: Annotated[LocaleHandler, Depends(use_locale)],
            kind: Annotated[ScheduleKind, Query(description="The kind of schedule to be aimed.")] = ScheduleKind.SYSTEM,
        ) -> list[ScheduleTargetDTO]:
            """The agent profiles the caller may aim a schedule of this kind at: for a system schedule, schedulable
            ones the caller administers; for a personal one, chat agents the caller may use."""
            return await ScheduleService.list_targets(user, kind, t)

        return self

    def get_schedule_capabilities(self, route: str = "/capabilities") -> Self:
        @self.router.get(route, tags=self.tags, response_model=ScheduleCapabilitiesDTO)
        async def get_schedule_capabilities(
            user: Annotated[UserIdentity, Security(self._scheduler())],
        ) -> ScheduleCapabilitiesDTO:
            """Whether the caller is a schedule admin, so the page offers system schedules only to those who may."""
            return ScheduleService.capabilities(user)

        return self

    def get_schedules(self, route: str = "") -> Self:
        @self.router.get(route, tags=self.tags, response_model=list[ScheduleDTO])
        async def get_schedules(
            user: Annotated[UserIdentity, Security(self._scheduler())],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> list[ScheduleDTO]:
            """The caller's own schedules; for a schedule admin, every schedule of the acting tenant they may see."""
            return await ScheduleService.list_schedules(user, t)

        return self

    def preview_schedule(self, route: str = "/preview") -> Self:
        @self.router.post(route, tags=self.tags, response_model=SchedulePreviewDTO)
        async def preview_schedule(
            request: SchedulePreviewRequest,
            user: Annotated[UserIdentity, Security(self._scheduler())],
        ) -> SchedulePreviewDTO:
            """The next runs of a cron being edited, and why saving it would be refused, if it would."""
            return await ScheduleService.preview(user, request)

        return self

    def get_schedule(self, route: str = _SCHEDULE_ROUTE) -> Self:
        @self.router.get(route, tags=self.tags, response_model=ScheduleDTO)
        async def get_schedule(
            schedule_id: _ScheduleId,
            user: Annotated[UserIdentity, Security(self._scheduler())],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> ScheduleDTO:
            return await ScheduleService.get_schedule(user, schedule_id, t)

        return self

    def create_schedule(self, route: str = "") -> Self:
        @self.router.post(route, tags=self.tags, response_model=ScheduleDTO, status_code=status.HTTP_201_CREATED)
        async def create_schedule(
            request: ScheduleCreateRequest,
            user: Annotated[UserIdentity, Security(self._scheduler())],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> ScheduleDTO:
            """Creates an active schedule in the acting tenant; it fires nothing that fell due before now."""
            return await ScheduleService.create_schedule(user, request, t)

        return self

    def update_schedule(self, route: str = _SCHEDULE_ROUTE) -> Self:
        @self.router.put(route, tags=self.tags, response_model=ScheduleDTO)
        async def update_schedule(
            schedule_id: _ScheduleId,
            request: ScheduleUpdateRequest,
            user: Annotated[UserIdentity, Security(self._scheduler())],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> ScheduleDTO:
            """Renames a schedule or changes its cron; a changed cron fires nothing that fell due before now."""
            return await ScheduleService.update_schedule(user, schedule_id, request, t)

        return self

    def pause_schedule(self, route: str = f"{_SCHEDULE_ROUTE}/pause") -> Self:
        @self.router.post(route, tags=self.tags, response_model=ScheduleDTO)
        async def pause_schedule(
            schedule_id: _ScheduleId,
            user: Annotated[UserIdentity, Security(self._scheduler())],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> ScheduleDTO:
            return await ScheduleService.set_active(user, schedule_id, False, t)

        return self

    def resume_schedule(self, route: str = f"{_SCHEDULE_ROUTE}/resume") -> Self:
        @self.router.post(route, tags=self.tags, response_model=ScheduleDTO)
        async def resume_schedule(
            schedule_id: _ScheduleId,
            user: Annotated[UserIdentity, Security(self._scheduler())],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> ScheduleDTO:
            """Resumes a paused schedule. The runs it missed while paused are not fired."""
            return await ScheduleService.set_active(user, schedule_id, True, t)

        return self

    def delete_schedule(self, route: str = _SCHEDULE_ROUTE) -> Self:
        @self.router.delete(route, tags=self.tags, status_code=status.HTTP_204_NO_CONTENT)
        async def delete_schedule(
            schedule_id: _ScheduleId,
            user: Annotated[UserIdentity, Security(self._scheduler())],
        ) -> None:
            await ScheduleService.delete_schedule(user, schedule_id)

        return self
