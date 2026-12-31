from enum import StrEnum


class AccessMatrixResourceType(StrEnum):
    """The kinds of resource an access-matrix row stands for."""

    SERVICE = "service"
    AGENT = "agent"
    PROCESS = "process"
    KNOWLEDGE = "knowledge"
    MODEL = "model"
