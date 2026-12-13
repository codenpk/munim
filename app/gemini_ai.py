"""Everything that calls Gemini (on Vertex AI, so it runs on your Google Cloud credits).

- parse_command: audio or text in Kannada/Hindi/Tamil/English (mixed) -> ParsedCommand
- read_plate: photo of a truck -> vehicle number
- answer_question: "who owes me the most?" answered only from the ledger
- draft_letter: reminder or MSMED Act demand letter in the buyer's language
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache

from .config import settings
from .models import ParsedCommand, PlateReading

log = logging.getLogger("munim.gemini")


@lru_cache(maxsize=1)
def _client():
    from google import genai  # imported lazily so tests run without the SDK configured
    return genai.Client(vertexai=True, project=settings.gcp_project, location=settings.gcp_location)


def _types():
    from google.genai import types
    return types


SYSTEM_PARSE = """You are Munim, a bookkeeping assistant for a small Indian manufacturer.
The owner speaks Kannada, Hindi, Tamil or English, often mixed in one sentence, often with
machine noise in the background. Turn what they said into one command.

Rules:
- Match customers and items ONLY to the ids in the lists given. Use spoken aliases, nicknames and
  transliterations (e.g. "Ganesh", "ಗಣೇಶ್", "गणेश" -> ganesh). If you cannot match, put null and
  add the field to `unclear`. Never invent an id.
- Numbers may be spoken in any language ("ainooru" = 500, "paanch sau" = 500, "ಐನೂರು" = 500,
  "dedh" = 1.5). Write them as digits.
- "30 din credit", "30 dina", "1 mahina udhaar" -> credit_days. If no credit is said, leave null.
- Only set rate or gst_rate if the speaker said them.
- If anything needed for the command is missing or unclear, list it in `unclear`; do not guess.
- readback: one or two short sentences in the SAME language and script the owner used, stating
  customer, each quantity and item, and credit days, ending with a yes/no question.
  Example (Hindi): "Sri Ganesh Traders ko 500 crate 40 litre, 30 din credit. Bhej doon?"
"""


def _context(customers: dict, catalog: dict) -> str:
    cust = [{"id": c.id, "name": c.name, "place": c.place} for c in customers.values()]
    items = [{"id": i.id, "name": i.name, "aliases": i.aliases, "unit": i.unit} for i in catalog.values()]
    return "Customers: " + json.dumps(cust, ensure_ascii=False) + "\nItems: " + json.dumps(items, ensure_ascii=False)


def parse_command(*, customers: dict, catalog: dict, audio: bytes | None = None,
                  mime_type: str = "audio/webm", text: str | None = None) -> ParsedCommand:
    types = _types()
    parts = [types.Part.from_text(text=_context(customers, catalog))]
    if audio:
        parts.append(types.Part.from_bytes(data=audio, mime_type=mime_type))
    if text:
        parts.append(types.Part.from_text(text="Owner said: " + text))
    resp = _client().models.generate_content(
        model=settings.gemini_model,
        contents=[types.Content(role="user", parts=parts)],
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PARSE,
            response_mime_type="application/json",
            response_schema=ParsedCommand,
            temperature=0,
        ),
    )
    return ParsedCommand.model_validate_json(resp.text)


SYSTEM_PLATE = """Read the vehicle registration number plate in this photo of a truck at a factory gate.
Indian formats: KA05AB1234, KA051234, DL1CAB1234, or Bharat series like 22BH1234AB.
Return letters and digits only, uppercase, no spaces. If the plate is not readable, return null
and say why in `note`. Do not guess characters you cannot see; lower the confidence instead."""


def read_plate(image: bytes, mime_type: str = "image/jpeg") -> PlateReading:
    types = _types()
    resp = _client().models.generate_content(
        model=settings.gemini_model,
        contents=[types.Content(role="user", parts=[types.Part.from_bytes(data=image, mime_type=mime_type)])],
        config=types.GenerateContentConfig(system_instruction=SYSTEM_PLATE, response_mime_type="application/json",
                                           response_schema=PlateReading, temperature=0),
    )
    return PlateReading.model_validate_json(resp.text)


SYSTEM_QA = """Answer the owner's question using ONLY the ledger JSON given. Be short (1-3 sentences),
give exact rupee amounts, and answer in the language code given. If the ledger cannot answer, say so."""


def answer_question(question: str, ledger: dict, language: str) -> str:
    types = _types()
    resp = _client().models.generate_content(
        model=settings.gemini_model,
        contents=f"Language: {language}\nQuestion: {question}\nLedger: {json.dumps(ledger, ensure_ascii=False, default=str)}",
        config=types.GenerateContentConfig(system_instruction=SYSTEM_QA, temperature=0),
    )
    return resp.text.strip()


SYSTEM_LETTER = """Draft a payment follow-up from a micro/small manufacturer to a business customer.
Use ONLY the facts given; do not invent amounts or dates. Polite but clear.
Stage "reminder": a short friendly WhatsApp-style note.
Stage "firm": a firmer note giving days overdue and asking for a payment date.
Stage "demand": a formal letter citing sections 15 and 16 of the MSMED Act, 2006, the due date,
the principal, interest at three times the RBI Bank Rate compounded monthly, and the option of the
MSME ODR portal. Add the line "Draft for review. Not legal advice." at the end.
Write in the language code given (English if 'en'). Plain text."""


def draft_letter(facts: dict, stage: str, language: str) -> str:
    types = _types()
    resp = _client().models.generate_content(
        model=settings.gemini_model,
        contents=f"Stage: {stage}\nLanguage: {language}\nFacts: {json.dumps(facts, ensure_ascii=False, default=str)}",
        config=types.GenerateContentConfig(system_instruction=SYSTEM_LETTER, temperature=0.2),
    )
    return resp.text.strip()
