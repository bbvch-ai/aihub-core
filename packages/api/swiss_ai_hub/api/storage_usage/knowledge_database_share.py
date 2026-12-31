from typing import Annotated

from pydantic import BaseModel, Field


class KnowledgeDatabaseShare(BaseModel):
    """The part of one knowledge database a tenant carries.

    Both names are kept because the backends key their sizes differently: SeaweedFS by the S3 bucket, FerretDB and
    Milvus by the database name, and the two can differ on rows adopted from older deployments.
    """

    bucket: Annotated[str, Field(description="S3 bucket of the database, as stored on SeaweedFS")]
    database: Annotated[str, Field(description="FerretDB database and Milvus collection of the database")]
    tenant: Annotated[str, Field(description="Tenant id, or the instance tenant when no tenant can access it")]
    share: Annotated[float, Field(gt=0, le=1, description="Fraction of the database booked to the tenant")]
