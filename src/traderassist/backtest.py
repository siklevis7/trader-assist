"""Event-driven backtester.

Uses exactly the same strategy code and trade-management rules as live trading:
- entry at the next bar's open (buys pay the spread),
- stop-loss and final target held at the broker,
- partial profit at 1R, then stop to break-even, then ATR trailing stop,
- all positions closed at the day-end time.
When a bar touches both the stop and a target, the stop is assumed to have been hit first.
Historical news is not available, so the news filter cannot be applied in backtests.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import Settings
from .models import Direction, SymbolSpec
from .stats import summarize
from .strategies import prepare, scan_frame
from .strategies.library import final_score

log = logging.getLogger(__name__)


@dataclass
class BTTrade:
    market: str
    strategy: str
    direction: str
    signal_time: pd.Timestamp
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry: float
    stop: float
    target: float
    exit_reason: str
    r: float                      # net R after costs
    reached_1r: bool              # label for the pattern learner
    conf_score: float
    features: dict = field(default_factory=dict)
    score: float = 0.0
    model_prob: float | None = None


def simulate_trade(df: pd.DataFrame, i: int, setup, spec: SymbolSpec, s: Settings) -> BTTrade | None:
    """Simulate one setup signalled on bar i. Returns None if it could not be entered."""
    n = len(df)
    if i + 1 >= n:
        return None
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    spread_pts = df["spread"].to_numpy()
    atr_arr = df["atr"].to_numpy()
    day_end = df["day_end"].to_numpy()
    idx = df.index
    d = setup.direction
    sign = d.sign
    pt = spec.point
    slip = s.slippage_points * pt

    j = i + 1
    spread = spread_pts[j] * pt
    entry = o[j] + (spread if d is Direction.BUY else 0.0) + sign * slip
    stop = setup.stop
    risk = (entry - stop) * sign
    if risk <= 0:
        return None
    if abs(entry - setup.entry) > 0.3 * setup.risk_distance:
        return None   # gapped away; live risk check would reject it
    if spread > s.max_spread_to_stop * risk:
        return None
    target = entry + sign * setup.rr * risk
    tp1 = entry + sign * risk

    # commission in R: commission per lot / money lost per lot at the stop
    loss_per_lot = risk / spec.tick_size * spec.tick_value
    comm_r = s.commission_per_lot / loss_per_lot if loss_per_lot > 0 else 0.0

    vol = 1.0
    realized = 0.0
    sl = stop
    partial = False
    reached_1r = False
    reason = "END OF DATA"
    exit_j = n - 1

    def exit_px(bid_px: float) -> float:
        # bars are bid prices: a buy closes at bid, a sell closes at ask
        return bid_px if d is Direction.BUY else bid_px + spread_pts[k] * pt

    for k in range(j, n):
        if k > j and day_end[k]:
            px = exit_px(o[k])
            realized += vol * (px - entry) * sign / risk
            reason, exit_j, vol = "DAY END", k, 0.0
            break
        lo, hi = exit_px(l[k]), exit_px(h[k])
        adverse = lo if d is Direction.BUY else hi
        favor = hi if d is Direction.BUY else lo
        # 1) stop first (conservative)
        if (adverse - sl) * sign <= 0:
            px = sl - sign * slip
            realized += vol * (px - entry) * sign / risk
            reason = ("BREAKEVEN" if abs(sl - entry) < 1e-12 else
                      "TRAILING STOP" if partial and (sl - entry) * sign > 0 else "SL")
            exit_j, vol = k, 0.0
            break
        # 2) final target
        if (favor - target) * sign >= 0:
            realized += vol * (target - entry) * sign / risk
            reached_1r = True
            reason, exit_j, vol = "TP", k, 0.0
            break
        # 3) partial at 1R
        if not partial and (favor - tp1) * sign >= 0:
            reached_1r = True
            if s.partial_close_fraction > 0:
                realized += s.partial_close_fraction * 1.0
                vol -= s.partial_close_fraction
            partial = True
            if s.move_to_breakeven:
                sl = entry
                if (adverse - sl) * sign <= 0:   # same bar came back: assume BE hit
                    realized += vol * 0.0
                    reason, exit_j, vol = "BREAKEVEN", k, 0.0
                    break
        # 4) trailing stop, applied from the next bar
        if s.trailing_stop and (c[k] - entry) * sign >= s.trail_after_r * risk \
                and not np.isnan(atr_arr[k]):
            new_sl = c[k] - sign * s.trail_atr_mult * atr_arr[k]
            if (new_sl - sl) * sign > 0:
                sl = new_sl
    if vol > 0:   # still open at end of data
        px = exit_px(c[n - 1])
        realized += vol * (px - entry) * sign / risk

    if partial and s.partial_close_fraction > 0 and \
            reason in ("SL", "BREAKEVEN", "TRAILING STOP", "DAY END", "TP"):
        reason = f"PARTIAL 1R + {reason}"
    net_r = realized - comm_r
    return BTTrade(market=setup.symbol, strategy=setup.strategy, direction=d.value,
                   signal_time=idx[i], entry_time=idx[j], exit_time=idx[exit_j], entry=entry,
                   stop=stop, target=target, exit_reason=reason, r=float(net_r),
                   reached_1r=reached_1r, conf_score=setup.score, features=dict(setup.features))


def run_market(entry_df: pd.DataFrame, htf_df: pd.DataFrame, market: str, spec: SymbolSpec,
               s: Settings, strategies=None) -> list[BTTrade]:
    """All trades for one market, one position at a time, no score filter (filter later)."""
    frame = prepare(entry_df, htf_df, market, s.bias_timeframe, s.day_end_time_ny,
                    entry_tf=s.entry_timeframe)
    setups = scan_frame(frame, market, spec.point, s.min_rr,
                        strategies=strategies if strategies is not None else s.strategies)
    trades: list[BTTrade] = []
    busy_until = None
    for i, setup in setups:
        t = frame.index[i]
        if busy_until is not None and t <= busy_until:
            continue
        tr = simulate_trade(frame, i, setup, spec, s)
        if tr is None:
            continue
        trades.append(tr)
        busy_until = tr.exit_time
    return trades


def apply_portfolio(trades: list[BTTrade], s: Settings, start_balance: float = 10_000.0,
                    min_score: float | None = None, model=None) -> pd.DataFrame:
    """Combine markets with the live risk rules: score threshold, max positions, daily limits."""
    if model is not None:
        probs = model.predict_many([t.features for t in trades]) if trades else []
        for t, p in zip(trades, probs):
            t.model_prob = float(p)
            t.score = final_score(t.conf_score, t.model_prob)
    else:
        for t in trades:
            t.score = t.conf_score
    thr = s.min_score if min_score is None else min_score
    cand = sorted((t for t in trades if t.score >= thr), key=lambda t: t.entry_time)

    rows = []
    equity = start_balance
    open_pos: list[BTTrade] = []
    day_stats: dict = {}
    streak = 0
    pending: list[tuple[pd.Timestamp, float]] = []   # (exit time, pnl) not yet booked
    for t in cand:
        # book exits that happened before this entry
        for et, pnl in sorted([p for p in pending if p[0] <= t.entry_time]):
            equity += pnl
            streak = streak + 1 if pnl < 0 else 0
        pending = [p for p in pending if p[0] > t.entry_time]
        open_pos = [p for p in open_pos if p.exit_time > t.entry_time]
        day = t.entry_time.tz_convert("America/New_York").normalize()
        ds = day_stats.setdefault(day, {"pnl": 0.0, "n": 0, "start": equity})
        if len(open_pos) >= s.max_open_positions:
            continue
        if any(p.market == t.market for p in open_pos):
            continue
        if ds["n"] >= s.max_trades_per_day:
            continue
        if -ds["pnl"] >= ds["start"] * s.daily_loss_limit_pct / 100:
            continue
        risk_pct = s.risk_pct_demo / (2 if streak >= s.losing_streak_reduce_after > 0 else 1)
        risk_money = equity * risk_pct / 100
        pnl = t.r * risk_money
        ds["n"] += 1
        ds["pnl"] += pnl   # counted against the day it was opened (conservative)
        pending.append((t.exit_time, pnl))
        open_pos.append(t)
        rows.append({"market": t.market, "strategy": t.strategy, "direction": t.direction,
                     "entry_time": t.entry_time, "exit_time": t.exit_time, "entry": t.entry,
                     "stop": t.stop, "target": t.target, "exit_reason": t.exit_reason,
                     "r": t.r, "score": t.score, "model_prob": t.model_prob,
                     "risk_money": risk_money, "pnl": pnl})
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values("exit_time").reset_index(drop=True)
        df["equity"] = start_balance + df["pnl"].cumsum()
    return df


def report(df: pd.DataFrame, start_balance: float = 10_000.0) -> dict:
    """Overall, per-market, per-strategy and monthly statistics."""
    if df.empty:
        return {"overall": summarize(pd.Series(dtype=float)), "by_market": {}, "by_strategy": {},
                "monthly": {}}
    out = {"overall": summarize(df["pnl"], df["r"], start_balance)}
    out["overall"]["return_pct"] = df["pnl"].sum() / start_balance * 100
    out["by_market"] = {m: summarize(g["pnl"], g["r"]) for m, g in df.groupby("market")}
    out["by_strategy"] = {m: summarize(g["pnl"], g["r"]) for m, g in df.groupby("strategy")}
    month = df["exit_time"].dt.tz_convert("UTC").dt.strftime("%Y-%m")
    out["monthly"] = df.groupby(month)["pnl"].sum().round(2).to_dict()
    return out


def passing_markets(rep: dict, min_trades: int = 30, min_pf: float = 1.2) -> list[str]:
    """Markets whose backtest earned their place (enough trades, profit factor above the bar)."""
    return [m for m, st in rep["by_market"].items()
            if st["trades"] >= min_trades and st["profit_factor"] >= min_pf and st["avg_r"] > 0]
