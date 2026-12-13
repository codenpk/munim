"""Munim AI prototype API.

Flow: speak -> /api/command (parse + read-back) -> /api/invoices/confirm (owner said yes)
      -> /api/invoices/{no}/ewb (Part A at Sandbox) -> /api/invoices/{no}/vehicle (plate photo, Part B)
      -> /api/dues (collections ladder + interest) -> /api/dues/{no}/letter
"""
from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import gemini_ai
from .ewb import build_lines, compute_totals, ewb_payload, normalise_plate, part_b_payload
from .interest import msmed_interest, stage
from .models import Intent, Invoice, ParsedCommand
from .sandbox_client import SandboxClient, SandboxError
from .store import Store

logging.basicConfig(level=logging.INFO)
app = FastAPI(title="Munim AI")
store = Store()
_sandbox: SandboxClient | None = None
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def sandbox() -> SandboxClient:
    global _sandbox
    if _sandbox is None:
        _sandbox = SandboxClient()
    return _sandbox


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------- voice / text command ----------
class CommandResult(BaseModel):
    parsed: ParsedCommand
    preview: Optional[Invoice] = None
    answer: Optional[str] = None
    error: Optional[str] = None


@app.post("/api/command", response_model=CommandResult)
async def command(audio: Optional[UploadFile] = File(None), text: Optional[str] = Form(None)):
    if not audio and not text:
        raise HTTPException(400, "Send audio or text")
    customers, catalog = store.customers(), store.catalog()
    audio_bytes = await audio.read() if audio else None
    mime = (audio.content_type or "audio/webm").split(";")[0] if audio else "audio/webm"
    parsed = gemini_ai.parse_command(customers=customers, catalog=catalog, audio=audio_bytes,
                                     mime_type=mime, text=text)
    res = CommandResult(parsed=parsed)
    if parsed.intent == Intent.create_invoice and not parsed.unclear and parsed.buyer_id in customers:
        try:
            lines = build_lines(parsed.lines, catalog, parsed.gst_rate)
            inv = Invoice(doc_no="(preview)", doc_date=date.today(), buyer_id=parsed.buyer_id, lines=lines,
                          credit_days=parsed.credit_days)
            res.preview = compute_totals(inv, store.seller(), customers[parsed.buyer_id])
        except ValueError as e:
            res.error = str(e)
    elif parsed.intent == Intent.query:
        res.answer = gemini_ai.answer_question(parsed.question or parsed.transcript, _ledger_summary(), parsed.language)
    return res


# ---------- invoices ----------
class ConfirmBody(BaseModel):
    parsed: ParsedCommand


@app.post("/api/invoices/confirm", response_model=Invoice)
def confirm_invoice(body: ConfirmBody):
    """Called only after the owner says yes to the read-back."""
    p = body.parsed
    customers, catalog = store.customers(), store.catalog()
    if p.intent != Intent.create_invoice or p.buyer_id not in customers or p.unclear:
        raise HTTPException(400, "Command is not a complete invoice")
    lines = build_lines(p.lines, catalog, p.gst_rate)
    inv = Invoice(doc_no=store.next_doc_no(), doc_date=date.today(), buyer_id=p.buyer_id, lines=lines,
                  credit_days=p.credit_days, status="confirmed")
    inv = compute_totals(inv, store.seller(), customers[p.buyer_id])
    store.save_invoice(inv)
    return inv


@app.get("/api/invoices")
def list_invoices():
    return [i.model_dump(mode="json") for i in sorted(store.invoices(), key=lambda i: i.doc_date, reverse=True)]


# ---------- e-way bill ----------
class EwbBody(BaseModel):
    distance_km: int = 0  # 0 = NIC computes from PIN codes
    transporter_id: str = ""
    transporter_name: str = ""


@app.post("/api/invoices/{doc_no}/ewb")
def generate_ewb(doc_no: str, body: EwbBody):
    inv = _get(doc_no)
    if inv.ewb_no:
        return {"invoice": inv, "already": True}
    if inv.total <= 50000:
        note = "Value is Rs 50,000 or less: an e-way bill may not be required. Generating anyway."
    else:
        note = None
    payload = ewb_payload(inv, store.seller(), store.customers()[inv.buyer_id], distance_km=body.distance_km,
                          transporter_id=body.transporter_id, transporter_name=body.transporter_name)
    try:
        res = sandbox().generate(payload)
    except SandboxError as e:
        raise HTTPException(502, {"message": str(e), "sandbox": e.body, "payload": payload})
    inv.ewb_no = str(res.get("ewayBillNo"))
    inv.ewb_valid_upto = res.get("validUpto")
    store.save_invoice(inv)
    return {"invoice": inv, "sandbox": res, "note": note}


@app.post("/api/invoices/{doc_no}/vehicle")
async def gate_vehicle(doc_no: str, photo: Optional[UploadFile] = File(None), spoken: Optional[str] = Form(None),
                       confirm: bool = Form(False), plate: Optional[str] = Form(None)):
    """Step 1 (confirm=false): read the plate from a photo or speech and return it for read-back.
    Step 2 (confirm=true, plate=...): send Part B to Sandbox."""
    inv = _get(doc_no)
    if not inv.ewb_no:
        raise HTTPException(400, "Generate the e-way bill (Part A) first")
    if not confirm:
        reading = None
        if photo:
            reading = gemini_ai.read_plate(await photo.read(), (photo.content_type or "image/jpeg"))
            candidate = normalise_plate(reading.plate)
        else:
            candidate = normalise_plate(spoken)
        return {"plate": candidate, "reading": reading,
                "valid": candidate is not None,
                "readback": f"Vehicle {' '.join(candidate)}. Confirm?" if candidate else "Could not read a valid number. Try again."}
    plate_ok = normalise_plate(plate)
    if not plate_ok:
        raise HTTPException(400, "Not a valid Indian vehicle number")
    seller = store.seller()
    payload = part_b_payload(inv.ewb_no, plate_ok, seller.place, seller.state_code)
    try:
        res = sandbox().update_vehicle(inv.ewb_no, payload)
    except SandboxError as e:
        raise HTTPException(502, {"message": str(e), "sandbox": e.body, "payload": payload})
    inv.vehicle_no, inv.status = plate_ok, "dispatched"
    inv.ewb_valid_upto = res.get("validUpto") or inv.ewb_valid_upto
    store.save_invoice(inv)
    return {"invoice": inv, "sandbox": res}


# ---------- collections ----------
@app.get("/api/dues")
def dues():
    customers, today = store.customers(), date.today()
    out = []
    for inv in store.invoices():
        balance = round(inv.total - inv.paid, 2)
        if balance <= 0:
            continue
        o = msmed_interest(balance, inv.doc_date, inv.credit_days, today)
        out.append({"doc_no": inv.doc_no, "buyer": customers[inv.buyer_id].name, "buyer_id": inv.buyer_id,
                    "balance": balance, "due_date": o.due_date, "days_late": o.days_late,
                    "interest": o.interest, "annual_rate_pct": o.annual_rate_pct, "stage": stage(o.days_late)})
    return sorted(out, key=lambda d: -d["days_late"])


class LetterBody(BaseModel):
    language: Optional[str] = None


@app.post("/api/dues/{doc_no}/letter")
def letter(doc_no: str, body: LetterBody):
    inv = _get(doc_no)
    buyer, seller = store.customers()[inv.buyer_id], store.seller()
    balance = round(inv.total - inv.paid, 2)
    o = msmed_interest(balance, inv.doc_date, inv.credit_days, date.today())
    facts = {"supplier": seller.name, "supplier_gstin": seller.gstin, "buyer": buyer.name, "buyer_gstin": buyer.gstin,
             "invoice_no": inv.doc_no, "invoice_date": inv.doc_date, "invoice_total": inv.total,
             "amount_unpaid": balance, "agreed_credit_days": inv.credit_days, "due_date": o.due_date,
             "days_overdue": o.days_late, "interest_rate_annual_pct": o.annual_rate_pct,
             "interest_to_date": o.interest, "acceptance_date_assumed": inv.doc_date}
    st = stage(o.days_late)
    text = gemini_ai.draft_letter(facts, st, body.language or buyer.language)
    return {"stage": st, "facts": facts, "letter": text}


# ---------- helpers ----------
def _get(doc_no: str) -> Invoice:
    try:
        return store.invoice(doc_no)
    except KeyError:
        raise HTTPException(404, f"No invoice {doc_no}")


def _ledger_summary() -> dict:
    return {"today": date.today(), "dues": dues(),
            "invoices": [{"doc_no": i.doc_no, "date": i.doc_date, "buyer": i.buyer_id, "total": i.total,
                          "paid": i.paid, "ewb_no": i.ewb_no} for i in store.invoices()]}
