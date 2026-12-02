from enum import StrEnum


class AccessMatrixResourceType(StrEnum):
    """The row groups of the access matrix, declared in the order the page shows them."""

    SERVICE = "service"
    AGENT = "agent"
    PROCESS = "process"
    KNOWLEDGE = "knowledge"
    MODEL = "model"
