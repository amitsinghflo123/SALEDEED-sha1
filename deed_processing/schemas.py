"""Internal evidence records and the separate, strict public deed contract."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


Number = int | float


class Rate(Strict):
    amount: Number | None
    unit: str | None


class Deed(Strict):
    seller_name: list[str]
    buyer_name: list[str]
    bigha: Number | None
    biswa: Number | None
    khasra_number: list[str]
    selling_price: Number | None
    sale_deed_date: str | None
    circle_rate_per_area: Rate
    circle_rate_amount: Number | None
    consideration_amount: Number | None
    buyer_address: str | None
    village: str | None
    property_address: str | None
    intended_land_use: str | None

    @field_validator("sale_deed_date")
    @classmethod
    def iso_date(cls, value):
        if value is not None and date.fromisoformat(value).isoformat() != value:
            raise ValueError("Use YYYY-MM-DD")
        return value


ARRAYS = {"seller_name", "buyer_name", "khasra_number"}
NUMBERS = {"bigha", "biswa", "selling_price", "circle_rate_per_area.amount",
           "circle_rate_amount", "consideration_amount"}


def empty_deed():
    data = {key: [] if key in ARRAYS else None for key in Deed.model_fields}
    data["circle_rate_per_area"] = {"amount": None, "unit": None}
    return Deed.model_validate(data).model_dump()


class Claim(Strict):
    field: Literal["seller_name", "buyer_name", "khasra_number", "bigha", "biswa",
                   "selling_price", "sale_deed_date", "circle_rate_per_area.amount",
                   "circle_rate_per_area.unit", "circle_rate_amount", "consideration_amount",
                   "buyer_address", "village", "property_address", "intended_land_use"]
    value: str | Number
    quote: str


class Decision(Strict):
    page: int
    relationship: Literal["NEW_DEED", "SAME_DEED", "UNCERTAIN", "UNASSIGNED"]
    reason: str
    quote: str
    claims: list[Claim]
    review: list[str]


class Batch(Strict):
    decisions: list[Decision]


class Finding(Strict):
    start_page: int
    end_page: int
    opening_page: int | None
    identifiers: list[str]
    evidence_pages: list[int]
    reason: str
    fields: Deed
    doubts: list[str]


class Review(Strict):
    deeds: list[Finding]
    unresolved_pages: list[int]
    limitations: list[str]


class Identifier(Strict):
    kind: Literal["stamp_certificate", "registration"]
    value: str
    page: int
    quote: str


class DeedResult(Strict):
    identifiers: list[Identifier]
    fields: Deed
    doubts: list[str]
