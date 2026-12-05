from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.api.routes.access.access_resource_node import AccessResourceNode


class AccessResourceTree(BaseModel):
    """The enumerable resources of one service in the two levels both the capability catalogue and the access
    matrix mirror: classes (or databases) and the instances (or namespaces) beneath each."""

    classes: Annotated[list[AccessResourceNode], Field(description="Agent or process classes, or databases.")]
    instances_by_class: Annotated[
        dict[str, list[AccessResourceNode]], Field(description="Instances or namespaces, keyed by class value.")
    ]
    param_names: Annotated[tuple[str, str], Field(description="The guard's (class, instance) path-parameter names.")]
