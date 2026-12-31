"""The identity a personal schedule's runs are checked as (#2656): never with the sysadmin bypass."""

from unittest.mock import patch

import pytest
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.testing.auth_utils import fake_user

from swiss_ai_hub.api.routes.schedule.schedule_access import ScheduleAccess


class TestTheRunOwner:
    @pytest.mark.parametrize(
        "flags",
        [{"is_sys_admin": True}, {"openwebui_sys_admin": True}, {"is_sys_admin": True, "openwebui_sys_admin": True}],
        ids=["sysadmin", "sysadmin via Open WebUI", "both"],
    )
    def test_never_carries_either_sysadmin_flag(self, flags: dict[str, bool]) -> None:
        """A personal run never gets the bypass, so a save is checked as the run will be."""
        user = fake_user().model_copy(update=flags)
        with patch.object(AccessChecker, "from_user"):
            owner = ScheduleAccess(user).as_run_owner()

        assert owner.is_sys_admin is False
        assert owner.openwebui_sys_admin is False

    def test_keeps_everything_else_of_the_caller(self) -> None:
        user = fake_user(is_sys_admin=True)
        with patch.object(AccessChecker, "from_user"):
            owner = ScheduleAccess(user).as_run_owner()

        assert owner.model_dump(exclude={"is_sys_admin", "openwebui_sys_admin"}) == user.model_dump(
            exclude={"is_sys_admin", "openwebui_sys_admin"}
        )
