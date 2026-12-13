"""Invoice maths and the mapping from our invoice to the NIC e-way bill payload (used by Sandbox).

Field names follow the NIC e-way bill API schema that Sandbox passes through.
"""
from __future__ import annotations

import re
from datetime import date

from .models import CatalogItem, Invoice, Line, Party

# Indian vehicle numbers: KA05AB1234, KA051234, DL1CAB1234, plus Bharat series 22BH1234AB.
PLATE_RE = re.compile(r"^(?:[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}|\d{2}BH\d{4}[A-Z]{1,2})$")


def normalise_plate(raw: str | None) -> str | None:
    if not raw:
        return None
    p = re.sub(r"[^A-Z0-9]", "", raw.upper())
    return p if PLATE_RE.match(p) else None


def build_lines(parsed_lines, catalog: dict[str, CatalogItem], gst_override: float | None) -> list[Line]:
    out = []
    for pl in parsed_lines:
        item = catalog.get(pl.item_id)
        if not item:
            raise ValueError(f"Unknown item '{pl.item_id}'")
        out.append(Line(item_id=item.id, name=item.name, hsn=item.hsn, unit=item.unit, qty=pl.qty,
                        rate=pl.rate if pl.rate else item.rate,
                        gst_rate=gst_override if gst_override is not None else item.gst_rate))
    return out


def compute_totals(inv: Invoice, seller: Party, buyer: Party) -> Invoice:
    """Intra-state supply: CGST + SGST. Inter-state: IGST."""
    taxable = round(sum(l.taxable for l in inv.lines), 2)
    tax = round(sum(l.taxable * l.gst_rate / 100 for l in inv.lines), 2)
    inv.taxable = taxable
    if seller.state_code == buyer.state_code:
        inv.cgst = inv.sgst = round(tax / 2, 2)
        inv.igst = 0
    else:
        inv.cgst = inv.sgst = 0
        inv.igst = tax
    inv.total = round(taxable + inv.cgst + inv.sgst + inv.igst, 2)
    return inv


def _d(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def ewb_payload(inv: Invoice, seller: Party, buyer: Party, *, distance_km: int = 0,
                vehicle_no: str | None = None, transporter_id: str = "", transporter_name: str = "") -> dict:
    """Part A (and Part B if a vehicle is known). distance 0 asks NIC to compute it from the PIN codes."""
    intra = seller.state_code == buyer.state_code
    items = []
    for l in inv.lines:
        items.append({
            "productName": l.name,
            "productDesc": l.name,
            "hsnCode": int(l.hsn),
            "quantity": l.qty,
            "qtyUnit": l.unit,
            "taxableAmount": l.taxable,
            "cgstRate": l.gst_rate / 2 if intra else 0,
            "sgstRate": l.gst_rate / 2 if intra else 0,
            "igstRate": 0 if intra else l.gst_rate,
            "cessRate": 0,
            "cessNonadvol": 0,
        })
    payload = {
        "supplyType": "O",          # outward
        "subSupplyType": "1",       # supply
        "docType": "INV",
        "docNo": inv.doc_no,
        "docDate": _d(inv.doc_date),
        "transactionType": 1,       # regular (bill-to = ship-to, so no Ship-To GSTIN needed)
        "fromGstin": seller.gstin,
        "fromTrdName": seller.name,
        "fromAddr1": seller.addr1,
        "fromAddr2": seller.addr2,
        "fromPlace": seller.place,
        "fromPincode": seller.pincode,
        "fromStateCode": seller.state_code,
        "actFromStateCode": seller.state_code,
        "toGstin": buyer.gstin,
        "toTrdName": buyer.name,
        "toAddr1": buyer.addr1,
        "toAddr2": buyer.addr2,
        "toPlace": buyer.place,
        "toPincode": buyer.pincode,
        "toStateCode": buyer.state_code,
        "actToStateCode": buyer.state_code,
        "totalValue": inv.taxable,
        "cgstValue": inv.cgst,
        "sgstValue": inv.sgst,
        "igstValue": inv.igst,
        "cessValue": 0,
        "cessNonAdvolValue": 0,
        "otherValue": 0,
        "totInvValue": inv.total,
        "transporterId": transporter_id,
        "transporterName": transporter_name,
        "transMode": "1",           # road
        "transDistance": str(distance_km),
        "itemList": items,
    }
    if vehicle_no:
        payload.update({"vehicleNo": vehicle_no, "vehicleType": "R"})
    return payload


def part_b_payload(ewb_no: str, vehicle_no: str, from_place: str, from_state: int,
                   reason_code: str = "4", reason_rem: str = "First time vehicle entry") -> dict:
    """reasonCode 1 = breakdown, 2 = transhipment, 3 = others, 4 = first time. Check your API's list."""
    return {
        "ewbNo": int(ewb_no),
        "vehicleNo": vehicle_no,
        "fromPlace": from_place,
        "fromState": from_state,
        "reasonCode": reason_code,
        "reasonRem": reason_rem,
        "transMode": "1",
        "vehicleType": "R",
    }
