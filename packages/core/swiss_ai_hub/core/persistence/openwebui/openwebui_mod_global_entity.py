import hashlib
from typing import ClassVar, Self

from mongoengine import Document, IntField, NotUniqueError, StringField


class OpenWebuiModGlobalEntity(Document):
    """One CAS record keeps saved settings separate from explicitly activated startup code."""

    meta = {"collection": "openwebui_mod_global"}
    STATE_ID: ClassVar[str] = "global"
    EMPTY_CONFIGURATION: ClassVar[str] = '{"version":0,"mods":[]}'
    EMPTY_STARTUP_SIGNATURE: ClassVar[str] = hashlib.sha256(b"[]").hexdigest()

    id = StringField(primary_key=True, default=STATE_ID)
    revision = IntField(required=True, default=0)
    desired_json = StringField(required=True, default=EMPTY_CONFIGURATION)
    committed_json = StringField(required=True, default=EMPTY_CONFIGURATION)
    desired_startup_signature = StringField(required=True, default=EMPTY_STARTUP_SIGNATURE)
    committed_startup_signature = StringField(required=True, default=EMPTY_STARTUP_SIGNATURE)
    startup_epoch = IntField(required=True, default=0)

    @classmethod
    def current(cls) -> Self:
        existing = cls.objects(id=cls.STATE_ID).first()
        if existing is not None:
            return existing
        try:
            return cls(id=cls.STATE_ID).save(force_insert=True)
        except NotUniqueError:
            return cls.objects.get(id=cls.STATE_ID)

    @classmethod
    def replace(cls, previous: Self, configuration_json: str, startup_signature: str) -> Self | None:
        changes = {
            "inc__revision": 1,
            "set__desired_json": configuration_json,
            "set__desired_startup_signature": startup_signature,
        }
        if startup_signature == previous.committed_startup_signature:
            changes.update(
                set__committed_json=configuration_json,
                set__committed_startup_signature=startup_signature,
            )
        return cls.objects(id=cls.STATE_ID, revision=previous.revision).modify(new=True, **changes)

    @classmethod
    def activate(cls, previous: Self) -> Self | None:
        return cls.objects(id=cls.STATE_ID, revision=previous.revision).modify(
            new=True,
            inc__revision=1,
            inc__startup_epoch=1,
            set__committed_json=previous.desired_json,
            set__committed_startup_signature=previous.desired_startup_signature,
        )
