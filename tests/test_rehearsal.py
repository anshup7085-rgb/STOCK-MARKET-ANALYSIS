"""
trading/fno/rehearsal.py, the live path in practice mode, on a fake Kite with a clock: at 13:00 a ticket with the
margin check; the holder's typed phrase confirms it (a wrong phrase, a late one or a second one is refused); the
orders a live step would send are written down exactly, with a resting stop-limit per leg; the trade is filled at
the live touch and closed at 15:15 or at the stop; no confirmation means no trade; a bid below the floor means no
fill; and no order call exists anywhere it reaches.
Run: PYTHONPATH=. python tests/test_rehearsal.py
"""

from __future__ import annotations

import json
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path

from tests.test_expiry_paper import Clock, FakeKite
from trading.fno import rehearsal as rh
from trading.journal import Journal

REPO = Path(__file__).resolve().parents[1]


class MarginKite(FakeKite):
    def basket_order_margins(self, orders, consider_positions=True, mode=None):
        self.asked.append(("basket_order_margins", len(orders)))
        assert all(o["order_type"] == "LIMIT" for o in orders)
        if any(o["transaction_type"] == "BUY" for o in orders):              # the iron fly: hedged, less margin
            assert len(orders) == 4
            return {"initial": {"total": 90000.0}, "final": {"total": 61000.25}}
        return {"initial": {"total": 260000.0}, "final": {"total": 182000.5}}

    def margins(self, segment=None):
        self.asked.append(("margins", segment))
        return {"net": 50000.0}


def _run_with_answer(kite, clock, out, phrase=None, at_second=40):
    """Run the practice day; the holder answers `at_second` seconds after the ticket appears."""
    answered = {}
    real_sleep = clock.sleep

    def sleep(s):
        real_sleep(s)
        tickets = rh.pending(out, clock.now())
        if phrase is not None and tickets and not answered:
            t = tickets[0]
            if (clock.now() - datetime.fromisoformat(t["created_at"])).total_seconds() >= at_second:
                answered["rec"] = rh.answer(t["id"], phrase(t) if callable(phrase) else phrase, "holder@test",
                                            out, clock.now())

    return rh.run(kite, clock.now, sleep, out, log=lambda *a: None), answered


def test_a_confirmed_practice_day_writes_the_live_orders_and_fills_them_at_the_touch():
    c, out = Clock(9, 30), Path(tempfile.mkdtemp())
    kite = MarginKite(c)
    res, ans = _run_with_answer(kite, c, out, phrase=lambda t: t["phrase"].lower())   # case does not matter
    assert res["result"] == "time" and res["net"] > 0
    recs = Journal(out / "journal.jsonl", "rehearsal").records()
    kinds = [r["type"] for r in recs]
    assert kinds == ["RH_TICKET", "RH_FLY_MARGIN", "RH_CONFIRMED", "RH_ORDERS", "RH_EXIT"]
    tk = recs[0]["payload"]
    fly = recs[1]["payload"]                                  # wings at the listed strikes nearest 85000 +/- 312
    assert fly["wings"] == {"CE": 85200.0, "PE": 84800.0} and fly["wing_asks"] == {"CE": 153.0, "PE": 153.0}
    assert fly["straddle_needed"] == 182000.5 and fly["fly_needed"] == 61000.25
    assert fly["net_credit_pts"] == 6.0 and fly["worst_loss_before_costs"] == 3880.0     # (200 - 6) x 20
    recs = [r for r in recs if r["type"] != "RH_FLY_MARGIN"]
    assert tk["phrase"] == "SELL 1 SENSEX 85000 STRADDLE" and tk["created_at"][11:19] == "13:00:00"
    lines = dict(tk["lines"])
    assert lines["Mode"].startswith("PRACTICE") and "needed Rs182,000, available Rs50,000" in lines["Margin"]
    assert "SHORT OF MARGIN" in lines["Margin"]
    orders = recs[2]["payload"]["orders"]
    sells = [o for o in orders if o["transaction_type"] == "SELL"]
    stops = [o for o in orders if o["order_type"] == "SL"]
    assert len(sells) == 2 and all(o["exchange"] == "BFO" and o["quantity"] == 20 and o["product"] == "MIS" for o in sells)
    assert len(stops) == 2 and all(o["price"] > o["trigger_price"] > 0 for o in stops)
    t = recs[2]["payload"]["trade"]
    for o in stops:                                               # far out: twice the stop's distance
        leg = "CE" if o["tradingsymbol"].endswith("CE") else "PE"
        assert o["trigger_price"] >= t["sold"][leg] + 2 * 0.30 * sum(t["sold"].values()) - 0.05
    assert recs[2]["payload"]["trade"]["entry_at"][11:19] == "13:00:40"       # filled when confirmed, not at 13:00
    ex = recs[3]["payload"]
    assert ex["reason"] == "time" and ex["exit_at"][11:19] == "15:15:00"
    assert sum(1 for o in ex["orders"] if "cancel" in o) == 2
    assert {a[0] for a in kite.asked} <= {"instruments", "ltp", "quote", "basket_order_margins", "margins"}
    assert rh.pending(out, c.now()) == []
    s = rh.summary(out)
    assert s["tickets"] == s["confirmed"] == s["trades"] == 1 and "1 confirmed in time" in rh.line(s)


def test_no_answer_wrong_phrase_late_or_twice_means_no_trade():
    c, out = Clock(12, 0), Path(tempfile.mkdtemp())
    res, _ = _run_with_answer(MarginKite(c), c, out, phrase=None)
    assert res == {"id": "20261210-SENSEX-85000", "result": "unconfirmed"}
    assert rh.run(MarginKite(c), c.now, c.sleep, out, log=lambda *a: None) is None      # one ticket a day
    # the answer's checks, on a fresh ticket
    out2 = Path(tempfile.mkdtemp())
    now = datetime(2026, 12, 10, 13, 0, tzinfo=c.t.tzinfo)
    tk = {"id": "20261210-SENSEX-85000", "underlying": "SENSEX", "created_at": now.isoformat(),
          "expires_at": (now + timedelta(seconds=180)).isoformat(), "phrase": "SELL 1 SENSEX 85000 STRADDLE", "lines": []}
    (out2 / "tickets").mkdir(parents=True)
    (out2 / "tickets" / f"{tk['id']}.json").write_text(json.dumps(tk))
    for bad, why in (("y", "does not match"), ("SELL 1 SENSEX 85100 STRADDLE", "does not match")):
        try:
            rh.answer(tk["id"], bad, "x", out2, now)
            raise AssertionError("must refuse")
        except ValueError as exc:
            assert why in str(exc)
    for bad_id in ("../../etc", "nope"):
        try:
            rh.answer(bad_id, tk["phrase"], "x", out2, now)
            raise AssertionError("must refuse")
        except ValueError as exc:
            assert "no such ticket" in str(exc)
    try:
        rh.answer(tk["id"], tk["phrase"], "x", out2, now + timedelta(seconds=181))
        raise AssertionError("must refuse a late answer")
    except ValueError as exc:
        assert "too late" in str(exc)
    assert rh.answer(tk["id"], "  sell 1 sensex 85000   straddle ", "x", out2, now)["phrase"] == tk["phrase"]
    try:
        rh.answer(tk["id"], tk["phrase"], "x", out2, now)
        raise AssertionError("must refuse a second answer")
    except ValueError as exc:
        assert "already answered" in str(exc)


def test_a_bid_fallen_below_the_floor_is_not_filled():
    c, out = Clock(12, 59), Path(tempfile.mkdtemp())

    class Falling(MarginKite):
        def quote(self, keys):
            q = super().quote(keys)
            if self.clock.t.strftime("%H:%M:%S") > "13:00:30":
                for v in q.values():
                    v["depth"]["buy"][0]["price"] = round(v["depth"]["buy"][0]["price"] * 0.5, 2)
            return q

    res, _ = _run_with_answer(Falling(c), c, out, phrase=lambda t: t["phrase"], at_second=60)
    assert res["result"] == "not filled"
    kinds = [r["type"] for r in Journal(out / "journal.jsonl", "rehearsal").records()]
    assert kinds == ["RH_TICKET", "RH_FLY_MARGIN", "RH_CONFIRMED", "RH_NOT_FILLED"]


def test_a_sharp_move_closes_at_the_stop():
    c, out = Clock(12, 59), Path(tempfile.mkdtemp())
    res, _ = _run_with_answer(MarginKite(c, jump_at="14:00"), c, out, phrase=lambda t: t["phrase"])
    assert res["result"] == "stop" and res["net"] < 0


def test_no_order_call_exists_in_the_practice_path():
    for f in ("trading/fno/rehearsal.py", "trading/fno/expiry_paper.py", "trading/fno/underlyings.py"):
        src = (REPO / f).read_text()
        for call in ("place_order", "modify_order", "cancel_order", "exit_order", "place_gtt"):
            assert call not in src, (f, call)


def test_the_dashboard_lists_and_confirms_a_ticket():
    import urllib.request
    from dashboard import serve
    out, pages = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    now = datetime.now(rh.IST)
    tk = {"id": "20991231-SENSEX-85000", "underlying": "SENSEX", "created_at": now.isoformat(),
          "expires_at": (now + timedelta(seconds=180)).isoformat(), "phrase": "SELL 1 SENSEX 85000 STRADDLE",
          "lines": [["Mode", "PRACTICE"]]}
    (out / "tickets").mkdir(parents=True)
    (out / "tickets" / f"{tk['id']}.json").write_text(json.dumps(tk))
    srv = serve.make_server("127.0.0.1", 0, pages=pages, need_login=False, practice_root=out)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        got = json.loads(urllib.request.urlopen(base + "/api/tickets").read())
        assert [t["id"] for t in got["tickets"]] == [tk["id"]]

        def post(body, ctype="application/json"):
            req = urllib.request.Request(base + "/api/confirm", data=json.dumps(body).encode(),
                                         headers={"Content-Type": ctype}, method="POST")
            try:
                return urllib.request.urlopen(req).status, None
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")

        assert post({"id": tk["id"], "phrase": "y"})[0] == 400
        assert post({"id": tk["id"], "phrase": tk["phrase"]}, "text/plain")[0] == 415
        assert post({"id": tk["id"], "phrase": tk["phrase"]})[0] == 200
        assert json.loads((out / "answers" / f"{tk['id']}.json").read_text())["by"] == "tailscale or this server"
        assert json.loads(urllib.request.urlopen(base + "/api/tickets").read())["tickets"] == []
    finally:
        srv.shutdown()


if __name__ == "__main__":
    import sys
    import traceback

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
        except Exception:
            failed += 1
            print(f"  FAIL  {fn.__name__}")
            traceback.print_exc()
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
