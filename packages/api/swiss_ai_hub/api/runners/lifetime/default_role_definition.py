from pydantic import BaseModel


class DefaultRoleDefinition(BaseModel):
    """A role every tenant is seeded with; seeding creates it once and never edits it afterwards."""

    name: str
    description: str
    access_rules: list[str]
