from datetime import datetime, timedelta, timezone

from openpyxl import load_workbook

from traderassist.broker.base import ClosedDeal
from traderassist.journal import Journal
from traderassist.models import AccountKind, OrderPlan


def _plan(setup):
    return OrderPlan(setup=setup, volume=0.50, entry=1.10001, stop=1.09800, target=1.10450,
                     risk_money=100.5, risk_pct=1.005, account_kind=AccountKind.DEMO)


def test_full_trade_lifecycle_with_partial(tmp_path, buy_setup):
    j = Journal(tmp_path / "j.db", tmp_path / "journal.xlsx")
    tid = j.record_open(_plan(buy_setup), ticket=111, fill_price=1.10001, account_login=1,
                        currency="USD", balance=10_000, point=0.00001)
    t0 = datetime.now(timezone.utc)
    # partial at 1R, then the stop is moved to break-even and hit
    j.apply_deals([ClosedDeal(111, "EURUSD", 0.25, 1.10202, t0, 50.25, -1.0, 0.0, "APP")],
                  balance_now=10_049.25, open_tickets={111})
    j.record_event(tid, "TP1", 1.10202, 0.25)
    j.record_event(tid, "SL_MOVED", 1.10001, 0, "break-even", sl=1.10001)
    closed = j.apply_deals([ClosedDeal(111, "EURUSD", 0.25, 1.10001, t0 + timedelta(minutes=30),
                                       0.0, -1.0, 0.0, "SL")], balance_now=10_048.25, open_tickets=set())
    assert closed == [tid]
    t = j.trades().iloc[0]
    assert t.status == "CLOSED"
    assert abs(t.net - 48.25) < 1e-9
    assert abs(t.r_multiple - 48.25 / 100.5) < 1e-9
    assert t.exit_reason == "PARTIAL 1R + BREAKEVEN"
    # duplicate deal reports must not be double-counted
    j.apply_deals([ClosedDeal(111, "EURUSD", 0.25, 1.10001, t0 + timedelta(minutes=30),
                              0.0, -1.0, 0.0, "SL")], balance_now=10_048.25, open_tickets=set())
    assert abs(j.trades().iloc[0].net - 48.25) < 1e-9

    wb = load_workbook(tmp_path / "journal.xlsx")
    assert {"Summary", "Trades", "Daily", "Monthly", "By Market", "By Strategy",
            "Equity Curve", "Signals Skipped"} <= set(wb.sheetnames)
    ws = wb["Trades"]
    assert ws.cell(row=2, column=7).value == "EURUSD"
    assert ws.cell(row=2, column=22).value == 48.25
    assert ws.cell(row=2, column=28).value == 48.25   # running P&L


def test_losing_trade_and_stats(tmp_path, buy_setup):
    j = Journal(tmp_path / "j.db", tmp_path / "journal.xlsx")
    j.record_open(_plan(buy_setup), 222, 1.10001, 1, "USD", 10_000, 0.00001)
    j.apply_deals([ClosedDeal(222, "EURUSD", 0.5, 1.09800, datetime.now(timezone.utc),
                              -100.5, -2.0, 0.0, "SL")], 9_897.5, set())
    perf = j.performance("DEMO")
    assert perf["trades"] == 1 and perf["losses"] == 1
    assert abs(perf["avg_r"] - (-102.5 / 100.5)) < 1e-9
    assert j.today_stats("DEMO")["consecutive_losses"] == 1


def test_excel_locked_is_retried(tmp_path, buy_setup, monkeypatch):
    j = Journal(tmp_path / "j.db", tmp_path / "journal.xlsx")
    import traderassist.journal as jm
    real = jm.os.replace
    monkeypatch.setattr(jm.os, "replace", lambda *a: (_ for _ in ()).throw(PermissionError()))
    j.record_open(_plan(buy_setup), 333, 1.10001, 1, "USD", 10_000, 0.00001)
    assert j.excel_pending and "open in Excel" in j.excel_error
    assert len(j.trades()) == 1          # data safe in the database
    monkeypatch.setattr(jm.os, "replace", real)
    assert j.refresh_excel() and not j.excel_pending
