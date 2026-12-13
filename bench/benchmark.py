"""Per-language accuracy benchmark, recorded in real shop/factory noise.

1. Record short clips on a phone (machines running), save them in bench/audio/.
2. List each clip in bench/manifest.csv with what was actually said:

   file,language,noise,buyer_id,item_id,qty,credit_days
   kn_01.webm,kn,factory,ganesh,crate40,500,30
   hi_01.webm,hi,factory,rk,crate25,70,
   mix_01.webm,kn+en,factory,lakshmi,bin,180,30

3. Run:  python -m bench.benchmark   (writes bench/results.md and bench/results.csv)

Each field is scored exact-match. "All fields" = the whole invoice was right first time.
"""
from __future__ import annotations

import csv
import mimetypes
import time
from collections import defaultdict
from pathlib import Path

from app import gemini_ai
from app.store import Store

HERE = Path(__file__).parent
FIELDS = ["buyer_id", "item_id", "qty", "credit_days"]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def score(row: dict, parsed) -> dict:
    line = parsed.lines[0] if parsed.lines else None
    got = {"buyer_id": parsed.buyer_id, "item_id": line.item_id if line else None,
           "qty": line.qty if line else None, "credit_days": parsed.credit_days}
    ok = {
        "buyer_id": got["buyer_id"] == row["buyer_id"],
        "item_id": got["item_id"] == row["item_id"],
        "qty": _num(got["qty"]) == _num(row["qty"]),
        "credit_days": _num(got["credit_days"]) == _num(row["credit_days"]),
    }
    return {"got": got, "ok": ok}


def main():
    store = Store()
    customers, catalog = store.customers(), store.catalog()
    rows = list(csv.DictReader(open(HERE / "manifest.csv", encoding="utf-8")))
    per_lang = defaultdict(lambda: {"n": 0, "all": 0, "secs": 0.0, **{f: 0 for f in FIELDS}})
    out_rows = []
    for row in rows:
        path = HERE / "audio" / row["file"]
        mime = mimetypes.guess_type(path.name)[0] or "audio/webm"
        t0 = time.time()
        try:
            parsed = gemini_ai.parse_command(customers=customers, catalog=catalog, audio=path.read_bytes(), mime_type=mime)
            s = score(row, parsed)
            transcript = parsed.transcript
        except Exception as e:  # count a failure as all fields wrong
            s = {"got": {}, "ok": {f: False for f in FIELDS}}
            transcript = f"ERROR: {e}"
        secs = time.time() - t0
        key = f"{row['language']} ({row['noise']})"
        agg = per_lang[key]
        agg["n"] += 1
        agg["secs"] += secs
        agg["all"] += all(s["ok"].values())
        for f in FIELDS:
            agg[f] += s["ok"][f]
        out_rows.append({**row, "transcript": transcript, "secs": round(secs, 2),
                         **{f"ok_{f}": int(s["ok"][f]) for f in FIELDS}})
        print(row["file"], "OK" if all(s["ok"].values()) else "MISS", s["got"])

    with open(HERE / "results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader()
        w.writerows(out_rows)

    pct = lambda a, n: f"{100 * a / n:.0f}%" if n else "-"
    lines = ["| Language (noise) | Clips | Customer | Item | Quantity | Credit days | All fields | Avg seconds |",
             "|---|---|---|---|---|---|---|---|"]
    for k, a in sorted(per_lang.items()):
        n = a["n"]
        lines.append(f"| {k} | {n} | {pct(a['buyer_id'], n)} | {pct(a['item_id'], n)} | {pct(a['qty'], n)} | "
                     f"{pct(a['credit_days'], n)} | {pct(a['all'], n)} | {a['secs'] / n:.1f} |")
    (HERE / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
