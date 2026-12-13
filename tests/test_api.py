"""End-to-end through the API with Gemini and Sandbox mocked (no network)."""
from fastapi.testclient import TestClient

from app import gemini_ai, main
from app.models import Intent, ParsedCommand, ParsedLine, PlateReading


class FakeSandbox:
    def generate(self, payload):
        assert payload["toGstin"] and payload["itemList"]
        return {"ewayBillNo": 331000000009, "validUpto": "12/12/2026 11:59:00 PM"}

    def update_vehicle(self, ewb_no, payload):
        assert payload["vehicleNo"] == "KA05AB1234" and payload["ewbNo"] == 331000000009
        return {"vehUpdDate": "11/12/2026", "validUpto": "12/12/2026 11:59:00 PM"}


def test_full_flow(monkeypatch):
    parsed = ParsedCommand(intent=Intent.create_invoice, transcript="Ganesh ko 500 crate, 30 din credit", language="hi",
                           buyer_id="ganesh", lines=[ParsedLine(item_id="crate40", qty=500)], credit_days=30,
                           readback="Sri Ganesh Traders ko 500 crate, 30 din credit. Bhej doon?")
    monkeypatch.setattr(gemini_ai, "parse_command", lambda **k: parsed)
    monkeypatch.setattr(gemini_ai, "read_plate", lambda img, mime: PlateReading(plate="KA 05 AB 1234", confidence=0.93))
    monkeypatch.setattr(gemini_ai, "draft_letter", lambda facts, stage, lang: f"{stage}:{facts['interest_to_date']}")
    monkeypatch.setattr(main, "_sandbox", FakeSandbox())
    c = TestClient(main.app)

    r = c.post("/api/command", data={"text": "Ganesh ko 500 crate"}).json()
    assert r["preview"]["total"] == 129800

    inv = c.post("/api/invoices/confirm", json={"parsed": parsed.model_dump(mode="json")}).json()
    no = inv["doc_no"]
    e = c.post(f"/api/invoices/{no}/ewb", json={}).json()
    assert e["invoice"]["ewb_no"] == "331000000009"

    step1 = c.post(f"/api/invoices/{no}/vehicle", files={"photo": ("t.jpg", b"x", "image/jpeg")}).json()
    assert step1["plate"] == "KA05AB1234" and step1["valid"]
    step2 = c.post(f"/api/invoices/{no}/vehicle", data={"confirm": "true", "plate": step1["plate"]}).json()
    assert step2["invoice"]["vehicle_no"] == "KA05AB1234"

    dues = c.get("/api/dues").json()
    assert dues[0]["stage"] == "demand" and dues[0]["interest"] > 0
    letter = c.post(f"/api/dues/{dues[0]['doc_no']}/letter", json={}).json()
    assert letter["letter"].startswith("demand:")
