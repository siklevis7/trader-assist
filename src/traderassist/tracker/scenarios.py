"""Every strategy scenario the tracker follows, and the per-market computation.

Scenario families:
  intraday : 6 strategy types x their exit styles x 2 timeframe pairs (M15/H1, H1/H4)   -> R units
  swing    : 4 daily-bar rules with overnight fees                                     -> R units
  effect   : intraday momentum (H1, M15), pre-FOMC drift, turn of month                -> basis points

The FORWARD record only counts trades signalled on or after FORWARD_START, the day the rules
were frozen: those prices were unknown when the rules were written, so it is genuine
out-of-sample evidence. The BASELINE is everything before that date.
"""
from __future__ import annotations

import logging
import math

import numpy as np
import pandas as pd

from ..research import EXITS, GRID, TIMEFRAMES, add_extra_indicators
from ..research import run as run_intraday
from ..short_effects import Costs, intraday_momentum, pre_fomc, turn_of_month
from ..strategies import prepare
from ..swing import RULES, SwapCost, add_daily_indicators, run_rule

log = logging.getLogger(__name__)

FORWARD_START = pd.Timestamp("2026-11-28", tz="UTC")
CODE_VERSION = 3          # bump when scenario logic changes, so cached baselines are rebuilt

STRATEGY_LABELS = {
    "trend_pullback": "Trend pullback", "opening_range_breakout": "Opening-range breakout",
    "level_sweep_reversal": "Liquidity-sweep reversal", "squeeze_breakout": "Squeeze breakout",
    "donchian_trend": "20-bar trend breakout", "rsi2_dip": "RSI(2) dip buying",
}
EXIT_LABELS = {
    "E0_current": "partial at 1R + break-even + trail", "E1_fixed2R": "fixed 2R target",
    "E2_fixed1.5R": "fixed 1.5R target", "E3_fixed3R": "fixed 3R target",
    "E4_trail": "ATR trailing stop", "E5_partial_noBE": "partial at 1R, no break-even",
    "M1_ema5_intraday": "exit on EMA5 (same day)", "M2_ema5_swing": "exit on EMA5 (multi-day)",
    "S1_trail_swing": "wide trailing stop (multi-day)",
}
EFFECT_LABELS = {
    "intraday_momentum_H1": ("Intraday momentum (last hour)", "Gao et al. 2018"),
    "intraday_momentum_M15": ("Intraday momentum (last 30 min)", "Gao et al. 2018"),
    "pre_fomc": ("Pre-Fed-meeting drift", "Lucca & Moench 2015"),
    "turn_of_month": ("Turn of the month", "Lakonishok & Smidt 1988"),
}

# Status rules (shown in the dashboard legend)
MIN_TRADES = 30


def scenario_list() -> list[dict]:
    out = []
    for etf, htf in TIMEFRAMES:
        for strat, exits in GRID.items():
            for ex in exits:
                out.append({"key": f"{strat}|{etf}|{ex}", "family": "intraday", "unit": "R",
                            "label": f"{STRATEGY_LABELS[strat]} - {etf} entry / {htf} trend - {EXIT_LABELS[ex]}",
                            "strategy": STRATEGY_LABELS[strat], "timeframe": etf, "exit": EXIT_LABELS[ex]})
    for rule, (desc, _) in RULES.items():
        out.append({"key": f"swing:{rule}", "family": "swing", "unit": "R", "label": f"Swing: {desc}",
                    "strategy": desc, "timeframe": "D1", "exit": "rule-based"})
    for eff, (name, ref) in EFFECT_LABELS.items():
        out.append({"key": f"effect:{eff}", "family": "effect", "unit": "bps", "label": f"{name} ({ref})",
                    "strategy": name, "timeframe": "H1" if "H1" in eff or eff == "pre_fomc" else
                    ("M15" if "M15" in eff else "D1"), "exit": "fixed window"})
    return out


SCENARIOS = scenario_list()
SCENARIO_KEYS = [s["key"] for s in SCENARIOS]


def classify(st: dict) -> str:
    """Plain-language verdict for a set of results."""
    if st["n"] < MIN_TRADES:
        return "too_few"
    if st["avg"] <= 0:
        return "losing"
    if st["t"] < 1.0:
        return "not_proven"
    if st["t"] < 2.0:
        return "promising"
    return "holding_up"


def stats(r) -> dict:
    r = np.asarray(r, dtype=float)
    n = len(r)
    if n == 0:
        out = {"n": 0, "avg": 0.0, "pf": 0.0, "t": 0.0, "win": 0.0, "total": 0.0, "worst_streak": 0}
    else:
        wins, losses = r[r > 0].sum(), -r[r < 0].sum()
        sd = r.std(ddof=1) if n > 1 else 0.0
        streak = best = 0
        for v in r:
            streak = streak + 1 if v < 0 else 0
            best = max(best, streak)
        out = {"n": int(n), "avg": float(r.mean()),
               "pf": float(wins / losses) if losses > 0 else (99.0 if wins > 0 else 0.0),
               # a t-score needs real variation: identical results (or n < 3) give no evidence
               "t": float(r.mean() / sd * math.sqrt(n)) if n >= 3 and sd > 1e-9 * max(1.0, abs(r.mean())) else 0.0,
               "win": float((r > 0).mean() * 100), "total": float(r.sum()), "worst_streak": int(best)}
    out["status"] = classify(out)
    return out


def _window(df: pd.DataFrame, col: str, lo, hi) -> pd.DataFrame:
    t = pd.to_datetime(df[col])
    if t.dt.tz is None:
        t = t.dt.tz_localize("UTC")
    mask = pd.Series(True, index=df.index)
    if lo is not None:
        mask &= t >= lo
    if hi is not None:
        mask &= t < hi
    return df[mask.to_numpy()]


def compute_symbol(job: dict) -> dict:
    """Run every scenario on one market. Returns {"results": {key: DataFrame(time, r)}, "errors": [...]}.

    job keys: symbol, market, data {M15,H1,H4,D1}, point, spec, swap (SwapCost), p75, median, lo, hi
    """
    data, spec, market = job["data"], job["spec"], job["market"]
    lo, hi = job.get("lo"), job.get("hi")
    p75, med = job["p75"], job["median"]
    results: dict[str, pd.DataFrame] = {}
    errors: list[str] = []

    def floored(df: pd.DataFrame) -> pd.DataFrame:
        d = df.copy()
        if p75 > 0:
            d["spread"] = np.maximum(d["spread"].fillna(0), p75)
        return d

    # ---- intraday families
    for etf, htf in TIMEFRAMES:
        e, h = data.get(etf), data.get(htf)
        if e is None or h is None or len(e) < 400 or len(h) < 150:
            continue
        try:
            frame = add_extra_indicators(prepare(floored(e).iloc[:-1], h.iloc[:-1], market, htf,
                                                 entry_tf=etf))
        except Exception as ex:   # unusual symbols: record and carry on
            errors.append(f"{etf} prepare: {ex}")
            continue
        for strat, exits in GRID.items():
            for exname in exits:
                key = f"{strat}|{etf}|{exname}"
                try:
                    tr = run_intraday(frame, market, spec, strat, EXITS[exname])
                    tr = tr[tr["reason"] != "END"]           # still open: not finished yet
                    tr = _window(tr, "signal_time", lo, hi)
                    results[key] = pd.DataFrame({"time": tr["signal_time"].to_numpy(),
                                                 "r": tr["r"].to_numpy()})
                except Exception as ex:
                    errors.append(f"{key}: {ex}")

    swap: SwapCost = job["swap"]
    # ---- swing
    d1 = data.get("D1")
    if d1 is not None and len(d1) >= 300:
        try:
            dd = add_daily_indicators(floored(d1).iloc[:-1])
            for rule in RULES:
                tr = run_rule(dd, rule, spec.point, swap)
                tr = tr[tr["reason"] != "END"]
                tr = _window(tr, "signal_time", lo, hi)
                results[f"swing:{rule}"] = pd.DataFrame({"time": tr["signal_time"].to_numpy(),
                                                         "r": tr["r"].to_numpy()})
        except Exception as ex:
            errors.append(f"swing: {ex}")

    # ---- published effects (returns in basis points)
    cf = float(job.get("cost_frac") or 0.0)      # public data: cost as a fraction of price
    costs = Costs(spread=p75 * spec.point, slip=0.25 * med * spec.point, frac_spread=cf, frac_slip=0.25 * cf)

    def add_effect(key, df, col="date"):
        df = _window(df, col, lo, hi)
        results[key] = pd.DataFrame({"time": pd.to_datetime(df[col]).to_numpy(),
                                     "r": (df["net"] * 1e4).to_numpy()})

    try:
        if data.get("H1") is not None and len(data["H1"]) > 100:
            add_effect("effect:intraday_momentum_H1", intraday_momentum(data["H1"].iloc[:-1], costs, 60))
            add_effect("effect:pre_fomc", pre_fomc(data["H1"].iloc[:-1], costs, swap))
        if data.get("M15") is not None and len(data["M15"]) > 400:
            add_effect("effect:intraday_momentum_M15", intraday_momentum(data["M15"].iloc[:-1], costs, 15))
        if d1 is not None and len(d1) > 60:
            add_effect("effect:turn_of_month", turn_of_month(d1.iloc[:-1], costs, swap))
    except Exception as ex:
        errors.append(f"effects: {ex}")

    return {"symbol": job["symbol"], "results": results, "errors": errors}
