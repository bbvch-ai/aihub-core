import re
from pathlib import Path

import pytest
import yaml

INFRA = Path(__file__).resolve().parents[2]
STAGES = ["dev", "local", "build", "nightly", "latest"]
PRIVATE_PATHS = [
    "/_aihub/mods/control",
    "/_aihub/mods/control/compile",
    "/_aihub/mods/control/global",
    "/_aihub/mods/control/restart",
    "/openwebui/_aihub/mods/control/global",
    "/_aihub%2Fmods%2Fcontrol/global",
    "/openwebui%2F_aihub/mods/control/global",
    "/openwebui/_aihub%2fmods/control/global",
]
PUBLIC_PATHS = [
    "/_aihub/mods/callables.json",
    "/_aihub/mods/tenants/one/configuration",
    "/_aihub/mods/tenants/one/mods/example/api/action",
    "/openwebui/_aihub/mods/callables.json",
    "/api/chat/completions",
    "/auth",
]


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("gpu", [False, True])
def test_generated_deployment_keeps_mod_control_private(stage: str, gpu: bool) -> None:
    compose = yaml.safe_load((INFRA / f"docker-compose.{stage}{'.gpu' if gpu else ''}.yml").read_text())
    services = compose["services"]
    assert services["open-webui"]["environment"]["SCIM_TOKEN"] == "${OPENWEBUI_SCIM_TOKEN}"
    if "sysadmin-api" in services:
        assert services["sysadmin-api"]["environment"]["OPENWEBUI_SCIM_TOKEN"] == "${OPENWEBUI_SCIM_TOKEN}"
    assert services["openwebui-mods-init"]["restart"] == "no"
    if stage == "dev":
        return

    labels = dict(label.split("=", 1) for label in services["open-webui"]["labels"])
    routers = {key: value for key, value in labels.items() if key.endswith(".rule")}
    assert len(routers) == 5, "Review any new Open WebUI ingress route for mod-control access"
    for name in ("default", "path"):
        rule = routers[f"traefik.http.routers.openwebui-{name}.rule"]
        exclusions = re.findall(r"!PathRegexp\(`([^`]+)`\)", rule)
        assert len(exclusions) == 1
        excluded = re.compile(exclusions[0])
        for path in PRIVATE_PATHS:
            assert excluded.search(path), (stage, name, path)
        for path in PUBLIC_PATHS:
            assert not excluded.search(path), (stage, name, path)

    for name in ("api-auth", "api", "static"):
        rule = routers[f"traefik.http.routers.openwebui-{name}.rule"]
        prefixes = re.findall(r"PathPrefix\(`([^`]+)`\)", rule)
        assert prefixes
        assert all(not path.startswith(prefix) for path in PRIVATE_PATHS for prefix in prefixes)
    strip_prefixes = {value for key, value in labels.items() if key.endswith(".stripprefix.prefixes")}
    assert strip_prefixes == {"/openwebui"}, "Review any new stripped alias for mod-control access"
