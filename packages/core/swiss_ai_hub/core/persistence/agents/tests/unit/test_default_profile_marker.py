"""The marker naming the tenant a default assistant was created for (`default_for_tenant_id`)."""

import pytest
from pymongo.asynchronous.database import AsyncDatabase

from swiss_ai_hub.core.i18n.locale_string import LocaleString
from swiss_ai_hub.core.persistence.agents.agent_config_entity_document import AgentConfigEntityDocument

pytestmark = pytest.mark.beanie


def _profile(agent_id: str, default_for_tenant_id: str | None = None) -> AgentConfigEntityDocument:
    return AgentConfigEntityDocument(
        agent_class="UniversalAgent",
        agent_id=agent_id,
        name=LocaleString(en="General Assistant"),
        description=LocaleString(en="Everyday assistant"),
        icon="mdi:assistant",
        config_data={"agent_id": agent_id},
        default_for_tenant_id=default_for_tenant_id,
    )


async def test_an_ordinary_profile_stores_no_marker(beanie_test_database: AsyncDatabase):
    profile = await _profile("hr").insert()

    stored = await beanie_test_database["agent_configs"].find_one({"_id": profile.id})

    assert "default_for_tenant_id" not in stored


async def test_only_marked_profiles_are_default_profiles():
    await _profile("general-assistant-aaaaaaaaaaaa", default_for_tenant_id="t1").insert()
    await _profile("hr").insert()

    defaults = await AgentConfigEntityDocument.find_default_profiles()

    assert [(profile.agent_id, profile.default_for_tenant_id) for profile in defaults] == [
        ("general-assistant-aaaaaaaaaaaa", "t1")
    ]


async def test_an_admin_edit_keeps_the_marker(beanie_test_database: AsyncDatabase):
    """Editing goes through `save_changes`, which writes only the changed fields."""
    profile = await _profile("general-assistant-aaaaaaaaaaaa", default_for_tenant_id="t1").insert()
    loaded = await AgentConfigEntityDocument.find_for_class_and_id("UniversalAgent", profile.agent_id)

    loaded.config_data = {"agent_id": profile.agent_id, "instructions": {"en": "Be brief."}}
    await loaded.save_changes()

    stored = await beanie_test_database["agent_configs"].find_one({"_id": profile.id})
    assert stored["default_for_tenant_id"] == "t1"
    assert stored["config_data"]["instructions"] == {"en": "Be brief."}
