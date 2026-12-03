from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.api.routes.access.dto.access_matrix_level import AccessMatrixLevel
from swiss_ai_hub.api.routes.access.dto.access_matrix_resource_type import AccessMatrixResourceType


class AccessMatrixResource(BaseModel):
    """One row of the access matrix before it is evaluated: which rule it checks and which service gates stand in
    front of it. Independent of any subject, so the per-user matrix can evaluate the same rows."""

    key: Annotated[
        str,
        Field(
            description="Stable row id: `<type>:<name>` for a top-level row, `<type>:<parent>:<name>` for a child "
            "(`service:<name>:<template>`, `agent:<class>:<id>`, `knowledge:<db>:<ns>`, `model:<cap>:<name>`)."
        ),
    ]
    type: Annotated[
        AccessMatrixResourceType,
        Field(description="The kind of resource; the page groups by section (the top-level service row), not by type."),
    ]
    label: Annotated[str, Field(description="Localised display name.")]
    technical_name: Annotated[
        str, Field(description="Service name, class, id, database, namespace, or `capability/model`.")
    ]
    icon: Annotated[str | None, Field(description="Iconify icon, if the resource has one.")] = None
    description: Annotated[
        str | None,
        Field(
            description="The capability catalogue's description of the row: set for a service's resource-wide "
            "capabilities and for a model that does more than answer chats."
        ),
    ] = None
    user_capability: Annotated[
        str | None,
        Field(description="What user access grants on this row, in the capability catalogue's words; null if none."),
    ] = None
    admin_capability: Annotated[
        str | None,
        Field(description="What admin access grants on this row, in the capability catalogue's words; null if none."),
    ] = None
    parent_key: Annotated[str | None, Field(description="Key of the parent row; null for top-level rows.")] = None
    depth: Annotated[
        int,
        Field(
            description="0 for a service section, 1 for its capabilities and resource classes/databases/model "
            "capabilities, 2 for instances/namespaces/models."
        ),
    ] = 0
    rule: Annotated[
        str | None,
        Field(
            description="The permission this row checks, in user form, except on a knowledge database, which "
            "checks its admin rule because managing is all a rule grants on a whole database. Null for a header row "
            "(no rule exists at that level) or for a resource whose identifier cannot be named in a rule."
        ),
    ] = None
    visibility_rule: Annotated[
        str | None,
        Field(
            description="An existence query that lifts no access to user access. Only agent classes have one: "
            "a class is shown to a tenant that holds any rule beneath it."
        ),
    ] = None
    user_gates: Annotated[
        list[str],
        Field(description="Services through which the resource can be used; any one open grants use. Empty: none."),
    ] = []
    admin_gate: Annotated[
        str | None, Field(description="The service whose routes administer the resource; null when there is none.")
    ] = None
    max_level: Annotated[
        AccessMatrixLevel,
        Field(description="The highest level the row can show, because no route of it acts on admin access."),
    ] = AccessMatrixLevel.ADMIN
    unaddressable: Annotated[
        bool,
        Field(description="The identifier (or its parent's) cannot be named in an access rule, so no cell is shown."),
    ] = False
