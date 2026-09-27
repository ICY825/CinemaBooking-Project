from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class CinemaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    city: str
    address: str
    phone: str | None
