"""Strict response schemas for the OpenAI-only rolling batches."""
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


def empty_deed():
    data = {key: [] if key in ARRAYS else None for key in Deed.model_fields}
    data["circle_rate_per_area"] = {"amount": None, "unit": None}
    return Deed.model_validate(data).model_dump()


# ---- OpenAI-only rolling batches (pipeline.py) ----

Signal = Literal["STAMP_FRONT", "DEED_TITLE", "EXECUTION_CLAUSE", "NEW_IDENTIFIER",
                 "NEW_PARTIES", "COVER_SHEET", "SHARED_PAGE"]


class Party(Strict):
    name: str
    represented_by: str | None


class SaleFields(Deed):
    """The 15 fields, with each seller and buyer listed once with its representative."""
    seller_name: list[Party]
    buyer_name: list[Party]


class Checklist(Strict):
    """Evidence the model used to recognise this deed as a separate sale."""
    stamp_certificate_numbers: list[str]
    stamp_front_pages: list[int]
    registration_numbers: list[str]
    deed_title: str | None
    execution_clause: str | None
    execution_page: int | None
    execution_date: str | None


PageType = Literal["STAMP_FRONT", "COVER_SHEET", "STAMP_BACK", "DEED_TITLE_OR_EXECUTION", "DEED_BODY",
                   "SCHEDULE_OR_MAP", "DECLARATION_OR_AFFIDAVIT", "REGISTRATION", "PHOTO_OR_ID",
                   "BLANK_OR_UNREADABLE", "OTHER"]


class PageCall(Strict):
    """Evidence comes first so the decision is made from it, not from habit."""
    page: int
    page_type: PageType
    certificate_numbers_on_page: list[str]
    registration_numbers_on_page: list[str]
    execution_clause_on_page: bool
    identity_test: str
    relationship: Literal["NEW_DEED", "SAME_DEED", "UNCERTAIN"]
    deed_number: int | None


class FoundValue(Strict):
    value: str
    page: int


class Conflict(Strict):
    """One item for which a deed's own pages print more than one value."""
    item: str
    values: list[FoundValue]
    used_value: str | None
    reason: str


class SaleDeed(Strict):
    deed_number: int
    start_page: int
    end_page: int
    why_new_deed: str
    signals: list[Signal]
    checklist: Checklist
    fields: SaleFields
    conflicts: list[Conflict]
    doubts: list[str]


class Rolling(Strict):
    """One batch answer: a decision per target page and the deeds that have a
    page in this batch (the open deed and new deeds). merger.merge_deeds
    keeps the earlier deeds."""
    page_decisions: list[PageCall]
    deeds: list[SaleDeed]
