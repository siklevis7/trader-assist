"""Trade journal.

Every trade event is stored first in a local SQLite database (the source of truth, safe from
crashes). The Excel workbook is then rebuilt from it after each event. If Excel has the file open
and locked, the rebuild is retried later; no data is lost.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import OrderPlan
from .stats import summarize

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket INTEGER, account_kind TEXT, account_login INTEGER, currency TEXT,
    symbol TEXT, direction TEXT, strategy TEXT, score REAL, model_prob REAL,
    volume REAL, volume_open REAL, entry_planned REAL, entry REAL,
    sl_initial REAL, sl_current REAL, tp1 REAL, tp REAL, point REAL,
    risk_money REAL, risk_pct REAL, balance_before REAL,
    open_time TEXT, close_time TEXT, exit_price REAL, exit_reason TEXT,
    profit REAL DEFAULT 0, commission REAL DEFAULT 0, swap REAL DEFAULT 0,
    net REAL, r_multiple REAL, balance_after REAL,
    status TEXT DEFAULT 'OPEN', partial_done INTEGER DEFAULT 0,
    reasons TEXT, notes TEXT DEFAULT '', setup_key TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id INTEGER, time TEXT, type TEXT, price REAL, volume REAL,
    profit REAL, detail TEXT
);
CREATE TABLE IF NOT EXISTS skipped (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    time TEXT, symbol TEXT, strategy TEXT, direction TEXT, score REAL,
    entry REAL, stop REAL, target REAL, reason TEXT
);
CREATE TABLE IF NOT EXISTS seen_deals (
    position_ticket INTEGER, time TEXT, volume REAL, price REAL,
    PRIMARY KEY (position_ticket, time, volume, price)
);
"""

HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(color="FFFFFF", bold=True)
WIN_FONT = Font(color="1B7F3B")
LOSS_FONT = Font(color="B3261E")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _local(ts: str | None):
    """UTC ISO string -> naive local datetime for Excel."""
    if not ts:
        return None
    return datetime.fromisoformat(ts).astimezone().replace(tzinfo=None)


class Journal:
    def __init__(self, db_path: Path, excel_path: Path):
        self.db_path = Path(db_path)
        self.excel_path = Path(excel_path)
        self._lock = threading.RLock()
        self.excel_pending = False
        self.excel_error = ""
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db_path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    # ----------------------------------------------------------------- recording
    def record_open(self, plan: OrderPlan, ticket: int, fill_price: float, account_login: int,
                    currency: str, balance: float, point: float) -> int:
        s = plan.setup
        # Risk is re-measured at the actual fill price.
        with self._lock, self._conn() as c:
            cur = c.execute(
                """INSERT INTO trades (ticket, account_kind, account_login, currency, symbol,
                   direction, strategy, score, model_prob, volume, volume_open, entry_planned,
                   entry, sl_initial, sl_current, tp1, tp, point, risk_money, risk_pct,
                   balance_before, open_time, reasons, setup_key)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (ticket, plan.account_kind.value, account_login, currency, s.symbol,
                 s.direction.value, s.strategy, round(s.score, 1), s.model_prob, plan.volume,
                 plan.volume, plan.entry, fill_price, plan.stop, plan.stop,
                 fill_price + s.direction.sign * abs(fill_price - plan.stop), plan.target, point,
                 plan.risk_money, plan.risk_pct, balance, _now(), json.dumps(s.reasons), s.key))
            tid = cur.lastrowid
            c.execute("INSERT INTO events (trade_id, time, type, price, volume, profit, detail) "
                      "VALUES (?,?,?,?,?,?,?)", (tid, _now(), "OPEN", fill_price, plan.volume, 0, ""))
        self.refresh_excel()
        return tid

    def record_event(self, trade_id: int, type_: str, price: float = 0.0, volume: float = 0.0,
                     detail: str = "", sl: float | None = None) -> None:
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO events (trade_id, time, type, price, volume, profit, detail) "
                      "VALUES (?,?,?,?,?,?,?)", (trade_id, _now(), type_, price, volume, 0, detail))
            if sl is not None:
                c.execute("UPDATE trades SET sl_current=? WHERE id=?", (sl, trade_id))
            if type_ == "TP1":   # 1R reached; the partial close itself arrives as a broker deal
                c.execute("UPDATE trades SET partial_done=1 WHERE id=?", (trade_id,))
        self.refresh_excel()

    def record_skipped(self, setup, reason: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO skipped (time, symbol, strategy, direction, score, entry, stop, "
                      "target, reason) VALUES (?,?,?,?,?,?,?,?,?)",
                      (_now(), setup.symbol, setup.strategy, setup.direction.value,
                       round(setup.score, 1), setup.entry, setup.stop, setup.target, reason))

    def apply_deals(self, deals, balance_now: float | None, open_tickets: set[int]) -> list[int]:
        """Book broker exit deals against open journal trades. Returns ids of trades now closed."""
        closed: list[int] = []
        with self._lock, self._conn() as c:
            for d in deals:
                row = c.execute("SELECT * FROM trades WHERE ticket=? AND status='OPEN'",
                                (d.position_ticket,)).fetchone()
                if row is None:
                    continue
                key = (d.position_ticket, d.time.isoformat(), d.volume, d.price)
                if c.execute("SELECT 1 FROM seen_deals WHERE position_ticket=? AND time=? AND "
                             "volume=? AND price=?", key).fetchone():
                    continue
                c.execute("INSERT INTO seen_deals VALUES (?,?,?,?)", key)
                vol_open = round(row["volume_open"] - d.volume, 8)
                c.execute("UPDATE trades SET profit=profit+?, commission=commission+?, swap=swap+?, "
                          "volume_open=? WHERE id=?",
                          (d.profit, d.commission, d.swap, max(vol_open, 0.0), row["id"]))
                kind = "CLOSE" if vol_open <= 1e-9 else "PARTIAL"
                c.execute("INSERT INTO events (trade_id, time, type, price, volume, profit, detail) "
                          "VALUES (?,?,?,?,?,?,?)",
                          (row["id"], d.time.isoformat(), kind, d.price, d.volume, d.profit, d.reason))
            # Any open trade whose position no longer exists at the broker is finished.
            for row in c.execute("SELECT * FROM trades WHERE status='OPEN'").fetchall():
                if row["ticket"] in open_tickets:
                    continue
                ev = c.execute("SELECT * FROM events WHERE trade_id=? AND type IN ('PARTIAL','CLOSE') "
                               "ORDER BY time", (row["id"],)).fetchall()
                if not ev:
                    continue  # exit deals not visible yet; try again next cycle
                if sum(e["volume"] for e in ev) < row["volume"] - 1e-9:
                    continue
                vol = sum(e["volume"] for e in ev)
                exit_px = sum(e["price"] * e["volume"] for e in ev) / vol
                last = ev[-1]["detail"]
                if last == "SL" and abs((row["sl_current"] or 0) - row["entry"]) <= 2 * (row["point"] or 0):
                    last = "BREAKEVEN"
                elif last == "SL" and row["sl_current"] != row["sl_initial"]:
                    last = "TRAILING STOP"
                elif last == "APP" and c.execute("SELECT 1 FROM events WHERE trade_id=? AND "
                                                 "type='DAY_END'", (row["id"],)).fetchone():
                    last = "DAY END"
                reason = f"PARTIAL 1R + {last}" if row["partial_done"] and len(ev) > 1 else last
                net = row["profit"] + row["commission"] + row["swap"]
                r_mult = net / row["risk_money"] if row["risk_money"] else 0.0
                c.execute("UPDATE trades SET status='CLOSED', close_time=?, exit_price=?, "
                          "exit_reason=?, net=?, r_multiple=?, balance_after=?, volume_open=0 "
                          "WHERE id=?", (ev[-1]["time"], exit_px, reason, net, r_mult,
                                         balance_now, row["id"]))
                closed.append(row["id"])
        if closed or deals:
            self.refresh_excel()
        return closed

    def set_note(self, trade_id: int, note: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("UPDATE trades SET notes=? WHERE id=?", (note, trade_id))
        self.refresh_excel()

    # ----------------------------------------------------------------- queries
    def trades(self, kind: str | None = None, status: str | None = None) -> pd.DataFrame:
        q, args = "SELECT * FROM trades WHERE 1=1", []
        if kind:
            q += " AND account_kind=?"
            args.append(kind)
        if status:
            q += " AND status=?"
            args.append(status)
        with self._conn() as c:
            return pd.read_sql_query(q + " ORDER BY id", c, params=args)

    def open_trade_by_ticket(self, ticket: int) -> sqlite3.Row | None:
        with self._conn() as c:
            return c.execute("SELECT * FROM trades WHERE ticket=? AND status='OPEN'",
                             (ticket,)).fetchone()

    def skipped(self) -> pd.DataFrame:
        with self._conn() as c:
            return pd.read_sql_query("SELECT * FROM skipped ORDER BY id", c)

    def today_stats(self, kind: str) -> dict:
        """Realized P&L, trade count and losing streak for today (local date)."""
        df = self.trades(kind)
        today = datetime.now().date()
        if df.empty:
            return {"realized": 0.0, "trades": 0, "consecutive_losses": 0}
        opened = df["open_time"].map(lambda t: _local(t).date())
        closed = df[df.status == "CLOSED"].copy()
        realized = 0.0
        if not closed.empty:
            cd = closed["close_time"].map(lambda t: _local(t).date())
            realized = float(closed.loc[cd == today, "net"].sum())
        streak = 0
        for v in closed.sort_values("close_time")["net"][::-1]:
            if v < 0:
                streak += 1
            else:
                break
        return {"realized": realized, "trades": int((opened == today).sum()),
                "consecutive_losses": streak}

    def performance(self, kind: str) -> dict:
        df = self.trades(kind, "CLOSED").sort_values("close_time")
        start = float(df["balance_before"].iloc[0]) if len(df) else 0.0
        out = summarize(df["net"].astype(float) if len(df) else pd.Series(dtype=float),
                        df["r_multiple"].astype(float) if len(df) else None, start)
        if len(df):
            first = _local(df["open_time"].min())
            out["days"] = (datetime.now() - first).days + 1
        else:
            out["days"] = 0
        return out

    # ----------------------------------------------------------------- Excel export
    def refresh_excel(self) -> bool:
        """Rebuild the workbook. Returns False if Excel has it locked (will retry next time)."""
        with self._lock:
            try:
                wb = self._build_workbook()
                tmp = self.excel_path.with_name(self.excel_path.stem + ".~tmp.xlsx")
                self.excel_path.parent.mkdir(parents=True, exist_ok=True)
                wb.save(tmp)
                os.replace(tmp, self.excel_path)
                self.excel_pending = False
                self.excel_error = ""
                return True
            except PermissionError:
                self.excel_pending = True
                self.excel_error = ("The journal spreadsheet is open in Excel. Close it and it will "
                                    "update automatically - nothing is lost.")
                log.info("Journal Excel locked; will retry")
                return False
            except Exception as e:  # never let a spreadsheet problem stop trading records
                self.excel_pending = True
                self.excel_error = f"Could not update the spreadsheet: {e}"
                log.exception("Journal Excel export failed")
                return False

    def _build_workbook(self) -> Workbook:
        df = self.trades()
        wb = Workbook()
        ws = wb.active
        ws.title = "Summary"
        self._sheet_summary(ws, df)
        self._sheet_trades(wb.create_sheet("Trades"), df)
        closed = df[df.status == "CLOSED"].copy()
        if not closed.empty:
            closed["close_local"] = closed["close_time"].map(_local)
            closed = closed.sort_values("close_local")
        self._sheet_period(wb.create_sheet("Daily"), closed, "D")
        self._sheet_period(wb.create_sheet("Monthly"), closed, "M")
        self._sheet_group(wb.create_sheet("By Market"), closed, "symbol", "Market")
        self._sheet_group(wb.create_sheet("By Strategy"), closed, "strategy", "Strategy")
        self._sheet_equity(wb.create_sheet("Equity Curve"), closed)
        self._sheet_skipped(wb.create_sheet("Signals Skipped"), self.skipped())
        return wb

    @staticmethod
    def _header(ws, cols: list[str], row: int = 1) -> None:
        for i, c in enumerate(cols, 1):
            cell = ws.cell(row=row, column=i, value=c)
            cell.fill, cell.font = HEADER_FILL, HEADER_FONT
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.freeze_panes = ws.cell(row=row + 1, column=1)

    @staticmethod
    def _widths(ws, widths: list[int]) -> None:
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

    def _sheet_summary(self, ws, df: pd.DataFrame) -> None:
        ws["A1"] = "TraderAssist - Trading Journal"
        ws["A1"].font = Font(size=16, bold=True)
        ws["A2"] = f"Updated {datetime.now():%Y-%m-%d %H:%M}. Paper, demo and live results are kept separate."
        cols = ["Account", "Trades", "Wins", "Losses", "Win rate %", "Net profit", "Avg win",
                "Avg loss", "Profit factor", "Avg R", "Total R", "Max drawdown",
                "Max drawdown %", "Longest losing streak", "Open trades"]
        self._header(ws, cols, row=4)
        r = 5
        for kind in ("PAPER", "DEMO", "LIVE"):
            perf = self.performance(kind)
            n_open = int(((df.account_kind == kind) & (df.status == "OPEN")).sum()) if len(df) else 0
            pf = perf["profit_factor"]
            vals = [kind, perf["trades"], perf["wins"], perf["losses"], round(perf["win_rate"], 1),
                    round(perf["net_profit"], 2), round(perf["avg_win"], 2), round(perf["avg_loss"], 2),
                    "inf" if pf == float("inf") else round(pf, 2), round(perf["avg_r"], 2),
                    round(perf["total_r"], 2), round(perf["max_drawdown"], 2),
                    round(perf["max_drawdown_pct"], 1), perf["longest_losing_streak"], n_open]
            for i, v in enumerate(vals, 1):
                ws.cell(row=r, column=i, value=v)
            r += 1
        self._widths(ws, [12] + [13] * (len(cols) - 1))
        ws["A10"] = "Sheets: Trades (every trade), Daily, Monthly, By Market, By Strategy, Equity Curve, Signals Skipped."

    def _sheet_trades(self, ws, df: pd.DataFrame) -> None:
        cols = ["#", "Account", "MT5 ticket", "Status", "Open time", "Close time", "Market",
                "Direction", "Strategy", "Score", "Lots", "Entry", "Stop-loss", "Take-profit 1 (1R)",
                "Take-profit final", "Exit price", "Exit reason", "Points", "Profit", "Commission",
                "Swap", "Net profit", "R-multiple", "Risked", "Risk %", "Balance before",
                "Balance after", "Running P&L (this account type)", "Why the trade was taken", "Notes"]
        self._header(ws, cols)
        running: dict[str, float] = {}
        closed_order = df[df.status == "CLOSED"].sort_values("close_time")
        run_map = {}
        for _, t in closed_order.iterrows():
            running[t.account_kind] = running.get(t.account_kind, 0.0) + float(t.net or 0)
            run_map[t.id] = running[t.account_kind]
        for i, (_, t) in enumerate(df.iterrows(), 2):
            closed = t.status == "CLOSED"
            pts = None
            if closed and t.point:
                sign = 1 if t.direction == "BUY" else -1
                pts = round(sign * (t.exit_price - t.entry) / t.point, 1)
            try:
                why = "; ".join(json.loads(t.reasons or "[]"))
            except (TypeError, json.JSONDecodeError):
                why = ""
            vals = [int(t.id), t.account_kind, t.ticket, t.status, _local(t.open_time),
                    _local(t.close_time), t.symbol, t.direction, t.strategy, t.score, t.volume,
                    t.entry, t.sl_initial, t.tp1, t.tp, t.exit_price if closed else None,
                    t.exit_reason, pts, round(t.profit, 2), round(t.commission, 2), round(t.swap, 2),
                    round(t.net, 2) if closed else None,
                    round(t.r_multiple, 2) if closed else None, round(t.risk_money, 2),
                    round(t.risk_pct, 2), round(t.balance_before, 2),
                    round(t.balance_after, 2) if closed and pd.notna(t.balance_after) else None,
                    round(run_map[t.id], 2) if t.id in run_map else None, why, t.notes]
            for j, v in enumerate(vals, 1):
                if isinstance(v, float) and pd.isna(v):
                    v = None
                cell = ws.cell(row=i, column=j, value=v)
                if j in (5, 6) and v is not None:
                    cell.number_format = "yyyy-mm-dd hh:mm"
            if closed:
                ws.cell(row=i, column=22).font = WIN_FONT if (t.net or 0) >= 0 else LOSS_FONT
        self._widths(ws, [5, 9, 12, 9, 17, 17, 10, 9, 18, 7, 7, 11, 11, 12, 12, 11, 22, 9, 10,
                          11, 8, 11, 10, 10, 8, 13, 13, 16, 60, 30])
        ws.auto_filter.ref = ws.dimensions

    def _sheet_period(self, ws, closed: pd.DataFrame, freq: str) -> None:
        label = "Date" if freq == "D" else "Month"
        cols = ["Account", label, "Trades", "Wins", "Losses", "Win rate %", "Net profit",
                "Total R", "Running P&L"]
        self._header(ws, cols)
        r = 2
        if not closed.empty:
            for kind, g in closed.groupby("account_kind", sort=False):
                key = g["close_local"].dt.to_period(freq)
                running = 0.0
                for period, gg in g.groupby(key):
                    net = float(gg["net"].sum())
                    running += net
                    wins = int((gg["net"] > 0).sum())
                    vals = [kind, str(period), len(gg), wins, int((gg["net"] < 0).sum()),
                            round(wins / len(gg) * 100, 1), round(net, 2),
                            round(float(gg["r_multiple"].sum()), 2), round(running, 2)]
                    for j, v in enumerate(vals, 1):
                        ws.cell(row=r, column=j, value=v)
                    ws.cell(row=r, column=7).font = WIN_FONT if net >= 0 else LOSS_FONT
                    r += 1
        self._widths(ws, [10, 12, 8, 7, 8, 10, 12, 9, 13])

    def _sheet_group(self, ws, closed: pd.DataFrame, col: str, label: str) -> None:
        cols = ["Account", label, "Trades", "Win rate %", "Net profit", "Avg win", "Avg loss",
                "Profit factor", "Avg R", "Max drawdown"]
        self._header(ws, cols)
        r = 2
        if not closed.empty:
            for (kind, key), g in closed.groupby(["account_kind", col]):
                s = summarize(g["net"].astype(float), g["r_multiple"].astype(float))
                pf = s["profit_factor"]
                vals = [kind, key, s["trades"], round(s["win_rate"], 1), round(s["net_profit"], 2),
                        round(s["avg_win"], 2), round(s["avg_loss"], 2),
                        "inf" if pf == float("inf") else round(pf, 2), round(s["avg_r"], 2),
                        round(s["max_drawdown"], 2)]
                for j, v in enumerate(vals, 1):
                    ws.cell(row=r, column=j, value=v)
                r += 1
        self._widths(ws, [10, 18, 8, 10, 12, 10, 10, 12, 8, 13])

    def _sheet_equity(self, ws, closed: pd.DataFrame) -> None:
        cols = ["Account", "Close time", "Trade #", "Net profit", "Running P&L"]
        self._header(ws, cols)
        r = 2
        first_row: dict[str, tuple[int, int]] = {}
        if not closed.empty:
            for kind, g in closed.groupby("account_kind", sort=False):
                start = r
                running = 0.0
                for _, t in g.iterrows():
                    running += float(t.net)
                    ws.cell(row=r, column=1, value=kind)
                    c = ws.cell(row=r, column=2, value=t.close_local)
                    c.number_format = "yyyy-mm-dd hh:mm"
                    ws.cell(row=r, column=3, value=int(t.id))
                    ws.cell(row=r, column=4, value=round(float(t.net), 2))
                    ws.cell(row=r, column=5, value=round(running, 2))
                    r += 1
                first_row[kind] = (start, r - 1)
        self._widths(ws, [10, 17, 8, 12, 13])
        anchor_row = 2
        for kind, (a, b) in first_row.items():
            ch = LineChart()
            ch.title = f"Equity curve - {kind}"
            ch.y_axis.title = "Running P&L"
            ch.x_axis.title = "Trade"
            ch.height, ch.width = 8, 18
            ch.add_data(Reference(ws, min_col=5, min_row=a, max_row=b), titles_from_data=False)
            ch.legend = None
            ws.add_chart(ch, f"G{anchor_row}")
            anchor_row += 17

    def _sheet_skipped(self, ws, sk: pd.DataFrame) -> None:
        cols = ["Time", "Market", "Strategy", "Direction", "Score", "Entry", "Stop", "Target", "Reason"]
        self._header(ws, cols)
        for i, (_, s) in enumerate(sk.iterrows(), 2):
            c = ws.cell(row=i, column=1, value=_local(s.time))
            c.number_format = "yyyy-mm-dd hh:mm"
            for j, v in enumerate([s.symbol, s.strategy, s.direction, s.score, s.entry, s.stop,
                                   s.target, s.reason], 2):
                ws.cell(row=i, column=j, value=v)
        self._widths(ws, [17, 10, 18, 9, 7, 11, 11, 11, 70])
