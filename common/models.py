# Shared models infrastructure for the API.
import uuid

from django.db import models


# Abstract timestamps shared by models that opt into this base class.
class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Configure TimeStampedModel fields, database options, or serializer exposure.
    class Meta:
        abstract = True


# Abstract UUID identity and timestamps for feature records.
class BaseModel(TimeStampedModel):
    """UUID primary key plus created/updated timestamps.

    Every table in the ERD (except users) should inherit from this.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Configure BaseModel fields, database options, or serializer exposure.
    class Meta:
        abstract = True
