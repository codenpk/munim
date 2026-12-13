from datetime import date

import httpx
import pytest

from app import ewb, interest
from app.models import Invoice, Line, ParsedLine, Party
from app.sandbox_client import SandboxClient, SandboxError

SELLER = Party(id="s", name="Seller", gstin="29AAAAA0000A1Z5", state_code=29, place="Bengaluru", pincode=560058)
KA = Party(id="b", name="Buyer KA", gstin="29BBBBB1111B1Z5", state_code=29, place="Tumakuru", pincode=572101)
TN = Party(id="t", name="Buyer TN", gstin="33CCCCC2222C1Z5", state_code=33, place="Hosur", pincode=635109)


def _inv(buyer):
    line = Line(item_id="c", name="Crate", hsn="3923", unit="NOS", qty=500, rate=220, gst_rate=18)
    return ewb.compute_totals(Invoice(doc_no="ML-1", doc_date=date(2026, 12, 11), buyer_id=buyer.id, lines=[line]),
                              SELLER, buyer)


def test_intra_state_splits_cgst_sgst():
    inv = _inv(KA)
    assert inv.taxable == 110000 and inv.cgst == inv.sgst == 9900 and inv.igst == 0 and inv.total == 129800


def test_inter_state_uses_igst():
    inv = _inv(TN)
    assert inv.igst == 19800 and inv.cgst == 0 and inv.total == 129800


def test_ewb_payload_fields():
    p = ewb.ewb_payload(_inv(TN), SELLER, TN)
    assert p["docDate"] == "11/12/2026" and p["fromStateCode"] == 29 and p["toStateCode"] == 33
    assert p["itemList"][0]["igstRate"] == 18 and p["itemList"][0]["hsnCode"] == 3923
    assert "vehicleNo" not in p  # Part A only


@pytest.mark.parametrize("raw,ok", [("KA 05 AB 1234", "KA05AB1234"), ("ka-51-1234", "KA511234"),
                                    ("22 BH 1234 AB", "22BH1234AB"), ("DL1CAB1234", "DL1CAB1234"),
                                    ("PVC1234", None), ("hello", None), (None, None)])
def test_plates(raw, ok):
    assert ewb.normalise_plate(raw) == ok


def test_due_date_rules():
    d = date(2026, 1, 1)
    assert interest.due_date(d, None) == date(2026, 1, 16)   # no agreement: 15 days
    assert interest.due_date(d, 30) == date(2026, 1, 31)
    assert interest.due_date(d, 90) == date(2026, 2, 15)     # capped at 45


def test_interest_compounds_monthly():
    o = interest.msmed_interest(100000, date(2026, 1, 1), 30, date(2026, 4, 1), bank_rate_pct=5.5)
    # 60 days late, 16.5% a year => 2 full months compounded
    assert o.days_late == 60 and o.annual_rate_pct == 16.5
    assert o.interest == round(100000 * ((1 + 0.165 / 12) ** 2 - 1), 2)
    assert interest.msmed_interest(100000, date(2026, 1, 1), 30, date(2026, 1, 20), 5.5).interest == 0


def test_build_lines_unknown_item():
    with pytest.raises(ValueError):
        ewb.build_lines([ParsedLine(item_id="unknown", qty=1)], {}, None)


def _mock_client(handler):
    return SandboxClient(http=httpx.Client(base_url="https://test", transport=httpx.MockTransport(handler)))


def test_sandbox_flow_and_errors(monkeypatch):
    calls = []

    def handler(req: httpx.Request):
        calls.append((req.method, req.url.path, req.headers.get("authorization")))
        if req.url.path == "/authenticate":
            return httpx.Response(200, json={"access_token": "PLAT"})
        if req.url.path.endswith("/authenticate"):
            return httpx.Response(200, json={"code": 200, "data": {"access_token": "EWB"}})
        if req.method == "POST":
            return httpx.Response(200, json={"code": 200, "data": {"status": "1", "data": {"ewayBillNo": 321000000001, "validUpto": "12/12/2026 11:59:00 PM"}}})
        return httpx.Response(200, json={"code": 200, "data": {"status": "0", "error": {"errorCodes": "619,"}}})

    c = _mock_client(handler)
    res = c.generate({"docNo": "x"})
    assert res["ewayBillNo"] == 321000000001
    assert calls[1][2] == "PLAT" and calls[2][2] == "EWB"  # no "Bearer"
    with pytest.raises(SandboxError, match="619"):
        c.update_vehicle("321000000001", {})
