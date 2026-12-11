"""Base class for every request body the API accepts."""

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """No type coercion ("5" is not an int, 1 is not a bool) and no unknown fields.

    Only for request bodies, which the dashboard builds with real JSON types. Response models
    that wrap vendor BMC data (schemas.py) stay lax on purpose: a quirky Redfish document must
    not turn a read into a 500.
    """

    model_config = ConfigDict(strict=True, extra="forbid")
