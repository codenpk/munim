"""Data shapes shared across the app. Gemini fills ParsedCommand; the rest is our ledger."""
from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class Party(BaseModel):
    id: str
    name: str
    gstin: str
    state_code: int
    addr1: str = ""
    addr2: str = ""
    place: str = ""
    pincode: int = 0
    phone: str = ""
    language: str = "en"  # language for reminders and letters


class CatalogItem(BaseModel):
    id: str
    name: str
    aliases: list[str] = []
    hsn: str
    unit: str = "NOS"  # NIC unit code: NOS, BOX, KGS, PCS ...
    rate: float  # price per unit, before GST
    gst_rate: float = 18.0


class Line(BaseModel):
    item_id: str
    name: str
    hsn: str
    unit: str
    qty: float
    rate: float
    gst_rate: float

    @property
    def taxable(self) -> float:
        return round(self.qty * self.rate, 2)


class Invoice(BaseModel):
    doc_no: str
    doc_date: date
    buyer_id: str
    lines: list[Line]
    credit_days: Optional[int] = None  # None = no written agreement (15-day rule)
    taxable: float = 0
    cgst: float = 0
    sgst: float = 0
    igst: float = 0
    total: float = 0
    paid: float = 0
    ewb_no: Optional[str] = None
    ewb_valid_upto: Optional[str] = None
    vehicle_no: Optional[str] = None
    status: str = "draft"  # draft | confirmed | dispatched


class Intent(str, Enum):
    create_invoice = "create_invoice"
    record_payment = "record_payment"
    query = "query"
    other = "other"


class ParsedLine(BaseModel):
    item_id: str = Field(description="id from the catalog, or 'unknown'")
    qty: float
    rate: Optional[float] = Field(None, description="only if the speaker said a price")


class ParsedCommand(BaseModel):
    """What Gemini returns for one spoken (or typed) instruction."""
    intent: Intent
    transcript: str = Field(description="What was said, in the original language and script")
    language: str = Field(description="BCP-47 code of the main language spoken, e.g. hi, kn, ta, en")
    buyer_id: Optional[str] = Field(None, description="customer id from the list, or null if unclear")
    lines: list[ParsedLine] = []
    credit_days: Optional[int] = None
    gst_rate: Optional[float] = Field(None, description="only if the speaker said a GST rate")
    payment_amount: Optional[float] = None
    question: Optional[str] = Field(None, description="for intent=query: the question in English")
    unclear: list[str] = Field([], description="fields that were missing or not understood")
    readback: str = Field(description="Short confirmation to read back to the owner, in the language they spoke, "
                                      "with every amount, quantity and name stated clearly")


class PlateReading(BaseModel):
    plate: Optional[str] = Field(None, description="Vehicle registration number, letters and digits only, uppercase")
    confidence: float = Field(description="0 to 1")
    note: str = ""
