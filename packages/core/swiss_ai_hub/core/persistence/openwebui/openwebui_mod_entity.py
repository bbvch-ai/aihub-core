from datetime import UTC, datetime
from typing import Self

from mongoengine import DateTimeField, Document, IntField, StringField

from swiss_ai_hub.core.infrastructure.openwebui.mods.openwebui_mod_package import OpenWebuiModPackage
from swiss_ai_hub.core.infrastructure.openwebui.mods.openwebui_mod_publication import OpenWebuiModPublication


class OpenWebuiModEntity(Document):
    meta = {"collection": "openwebui_mods", "indexes": ["publication"]}

    mod_id = StringField(primary_key=True)
    source_revision = StringField(required=True)
    publication = StringField(required=True)
    manifest_json = StringField(required=True)
    publication_manifest_json = StringField(required=True)
    installed_at = DateTimeField(required=True)
    archive_bytes = IntField(required=True)
    installed_by = StringField(required=True)

    @classmethod
    def install(
        cls,
        source: OpenWebuiModPackage,
        publication: OpenWebuiModPublication,
        installed_by: str,
        archive_bytes: int,
        *,
        replace: bool,
    ) -> Self:
        now = datetime.now(UTC)
        metadata = {
            "source_revision": source.revision,
            "publication": publication.revision,
            "archive_bytes": archive_bytes,
            "manifest_json": source.manifest.model_dump_json(),
            "publication_manifest_json": publication.manifest.model_dump_json(),
            # First inserts return this object, so match MongoDB's persisted millisecond precision.
            "installed_at": now.replace(microsecond=now.microsecond // 1000 * 1000),
            "installed_by": installed_by,
        }
        if not replace:
            return cls(mod_id=source.manifest.id, **metadata).save(force_insert=True)
        return cls.objects(mod_id=source.manifest.id).modify(
            upsert=True,
            new=True,
            **{f"set__{name}": value for name, value in metadata.items()},
        )

    @classmethod
    def find_mod(cls, mod_id: str) -> Self | None:
        return cls.objects(mod_id=mod_id).first()

    @classmethod
    def find_publication(cls, revision: str) -> Self | None:
        return cls.objects(publication=revision).first()

    @classmethod
    def installed(cls) -> list[Self]:
        return list(cls.objects.order_by("mod_id"))
