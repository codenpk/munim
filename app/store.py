"""A tiny JSON-file ledger for the prototype. Swap for Firestore or Cloud SQL after the hackathon.

The seed data uses placeholder GSTINs. Replace the seller and customers with the TEST GSTINs
from Sandbox's e-way bill test cases, or the sandbox will reject the e-way bill.
"""
from __future__ import annotations

import json
import threading
from datetime import date, timedelta
from pathlib import Path

from .config import settings
from .models import CatalogItem, Invoice, Line, Party

_lock = threading.Lock()


def _seed() -> dict:
    today = date.today()
    seller = Party(id="seller", name="Sri Lakshmi Plastics", gstin="29AAAAA0000A1Z5", state_code=29,
                   addr1="Plot 12, KIADB Industrial Area", addr2="Peenya", place="Bengaluru", pincode=560058)
    customers = [
        Party(id="ganesh", name="Sri Ganesh Traders", gstin="29BBBBB1111B1Z5", state_code=29,
              addr1="45 Main Road", place="Tumakuru", pincode=572101, language="kn"),
        Party(id="lakshmi", name="Lakshmi Agencies", gstin="33CCCCC2222C1Z5", state_code=33,
              addr1="12 Bazaar Street", place="Hosur", pincode=635109, language="ta"),
        Party(id="rk", name="RK Distributors", gstin="29DDDDD3333D1Z5", state_code=29,
              addr1="8 Market Yard", place="Mysuru", pincode=570001, language="hi"),
    ]
    catalog = [
        CatalogItem(id="crate40", name="Plastic Crate 40L", aliases=["crate", "crate 40", "40 litre crate", "ಕ್ರೇಟ್", "क्रेट"],
                    hsn="3923", unit="NOS", rate=220.0, gst_rate=18.0),
        CatalogItem(id="crate25", name="Plastic Crate 25L", aliases=["small crate", "25 litre crate"],
                    hsn="3923", unit="NOS", rate=160.0, gst_rate=18.0),
        CatalogItem(id="bin", name="Dustbin 60L", aliases=["dustbin", "bin", "kachra dabba"],
                    hsn="3924", unit="NOS", rate=310.0, gst_rate=18.0),
    ]

    def inv(no, days_ago, buyer, qty, item, credit, paid=0.0):
        it = next(c for c in catalog if c.id == item)
        line = Line(item_id=it.id, name=it.name, hsn=it.hsn, unit=it.unit, qty=qty, rate=it.rate, gst_rate=it.gst_rate)
        taxable = line.taxable
        b = next(c for c in customers if c.id == buyer)
        tax = round(taxable * it.gst_rate / 100, 2)
        intra = b.state_code == seller.state_code
        return Invoice(doc_no=no, doc_date=today - timedelta(days=days_ago), buyer_id=buyer, lines=[line],
                       credit_days=credit, taxable=taxable, cgst=tax / 2 if intra else 0, sgst=tax / 2 if intra else 0,
                       igst=0 if intra else tax, total=round(taxable + tax, 2), paid=paid, status="dispatched")

    invoices = [inv("ML-0131", 82, "ganesh", 500, "crate40", 30),   # ~52 days late
                inv("ML-0135", 61, "lakshmi", 180, "bin", 30),     # ~31 days late
                inv("ML-0139", 39, "rk", 70, "crate25", 30)]       # ~9 days late
    return {"seller": seller.model_dump(mode="json"), "customers": [c.model_dump(mode="json") for c in customers],
            "catalog": [c.model_dump(mode="json") for c in catalog],
            "invoices": [i.model_dump(mode="json") for i in invoices], "next_no": 142}


class Store:
    def __init__(self, path: str | None = None):
        self.path = Path(path or settings.data_file)
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._write(_seed())

    def _read(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, data: dict) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    # read helpers
    def seller(self) -> Party:
        return Party(**self._read()["seller"])

    def customers(self) -> dict[str, Party]:
        return {c["id"]: Party(**c) for c in self._read()["customers"]}

    def catalog(self) -> dict[str, CatalogItem]:
        return {c["id"]: CatalogItem(**c) for c in self._read()["catalog"]}

    def invoices(self) -> list[Invoice]:
        return [Invoice(**i) for i in self._read()["invoices"]]

    def invoice(self, doc_no: str) -> Invoice:
        for i in self.invoices():
            if i.doc_no == doc_no:
                return i
        raise KeyError(doc_no)

    # write helpers
    def next_doc_no(self) -> str:
        with _lock:
            d = self._read()
            n = d["next_no"]
            d["next_no"] = n + 1
            self._write(d)
        return f"ML-{n:04d}"

    def save_invoice(self, inv: Invoice) -> None:
        with _lock:
            d = self._read()
            d["invoices"] = [i for i in d["invoices"] if i["doc_no"] != inv.doc_no] + [inv.model_dump(mode="json")]
            self._write(d)
