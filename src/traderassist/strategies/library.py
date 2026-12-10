"""Day-trading strategies and confluence scoring.

Each strategy looks at one CLOSED bar and returns a Setup or None. They only read data up to and
including that bar, so the same code drives live signals and backtests (no look-ahead).

The scoring encodes what disciplined professional day traders look for: trade with the
higher-timeframe trend, in the right market regime, from a key level, in an active session, with
momentum and volume behind the move, and with clear room to the target.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..analysis.levels import nearest_round, opposing_level
from ..analysis.regime import CHAOTIC, RANGE, TRANSITION, TREND_DOWN, TREND_UP
from ..models import Direction, Setup

MIN_STOP_ATR = 0.8
MAX_STOP_ATR = 2.5

STRATEGY_IDS = {"h1_trend_breakout": 4, "trend_pullback": 0, "opening_range_breakout": 1, "level_sweep_reversal": 2,
                "squeeze_breakout": 3}
REGIME_IDS = {TREND_UP: 0, TREND_DOWN: 1, RANGE: 2, TRANSITION: 3, CHAOTIC: 4}

LEVEL_KEYS = ("pdh", "pdl", "asia_h", "asia_l", "swing_h", "swing_l")


@dataclass
class Bar:
    """Convenient accessor for frame arrays at bar i."""
    A: dict
    i: int

    def __getattr__(self, k):
        return self.A[k][self.i]

    def at(self, k, offset=0):
        return self.A[k][self.i + offset]

    def window(self, k, n):
        return self.A[k][max(0, self.i - n + 1): self.i + 1]


def _ok(*vals) -> bool:
    return all(v is not None and not (isinstance(v, float) and math.isnan(v)) for v in vals)


def _levels(b: Bar) -> dict[str, float]:
    lv = {k: float(b.at(k)) for k in LEVEL_KEYS if _ok(float(b.at(k)))}
    lv["round"] = nearest_round(float(b.close))
    return lv


def _clamp_stop(entry: float, stop: float, atr_v: float, d: Direction) -> float | None:
    dist = abs(entry - stop)
    if dist < MIN_STOP_ATR * atr_v:
        stop = entry - d.sign * MIN_STOP_ATR * atr_v
    elif dist > MAX_STOP_ATR * atr_v:
        return None
    return stop


def _make(b: Bar, market: str, name: str, d: Direction, stop: float, rr: float,
          reasons: list[str], level_hit: str = "") -> Setup | None:
    entry = float(b.close)
    atr_v = float(b.atr)
    stop = _clamp_stop(entry, stop, atr_v, d)
    if stop is None:
        return None
    risk = abs(entry - stop)
    target = entry + d.sign * rr * risk
    s = Setup(symbol=market, strategy=name, direction=d, entry=entry, stop=float(stop),
              target=float(target), bar_time=b.A["_index"][b.i].to_pydatetime(), reasons=reasons)
    s.features["_level_hit"] = 1.0 if level_hit else 0.0
    return s


# ---------------------------------------------------------------------------- strategies

def trend_pullback(b: Bar, market: str, rr: float) -> Setup | None:
    """Buy pullbacks to the 20/50 EMA zone in an uptrend (mirror for downtrends)."""
    if b.regime not in (TREND_UP, TREND_DOWN) or b.i < 6:
        return None
    d = Direction.BUY if b.regime == TREND_UP else Direction.SELL
    atr_v = b.atr
    if d is Direction.BUY:
        if not (b.ema20 > b.ema50 and b.htf_bias == 1):
            return None
        lows = b.window("low", 4)
        touched = lows.min() <= b.ema20 + 0.2 * atr_v
        held = lows.min() >= b.ema50 - 0.5 * atr_v
        rsi_reset = b.rsi_min5 < 50 and b.rsi > 45
        trigger = b.close > b.at("high", -1) and b.close > b.ema20 and b.close > b.open
        if not (touched and held and rsi_reset and trigger):
            return None
        swing_low = b.window("low", 6).min()
        stop = swing_low - 0.2 * atr_v
        pull_extreme = lows.min()
    else:
        if not (b.ema20 < b.ema50 and b.htf_bias == -1):
            return None
        highs = b.window("high", 4)
        touched = highs.max() >= b.ema20 - 0.2 * atr_v
        held = highs.max() <= b.ema50 + 0.5 * atr_v
        rsi_reset = b.rsi_max5 > 50 and b.rsi < 55
        trigger = b.close < b.at("low", -1) and b.close < b.ema20 and b.close < b.open
        if not (touched and held and rsi_reset and trigger):
            return None
        stop = b.window("high", 6).max() + 0.2 * atr_v
        pull_extreme = highs.max()
    lv = _levels(b)
    level_hit = next((k for k, v in lv.items() if abs(v - pull_extreme) <= 0.5 * atr_v), "")
    reasons = [f"Higher timeframe {'uptrend' if d is Direction.BUY else 'downtrend'} (ADX {b.htf_adx:.0f})",
               "Pullback into the 20/50 EMA value zone",
               "RSI reset and momentum candle resumed the trend"]
    if level_hit:
        reasons.append(f"Pullback held at a key level ({level_hit})")
    return _make(b, market, "trend_pullback", d, stop, rr, reasons, level_hit)


def opening_range_breakout(b: Bar, market: str, rr: float) -> Setup | None:
    """Trade the first decisive break of the first 30 minutes' range of the session."""
    mins = b.mins_in_session
    if mins < 30 or mins > 150 or b.regime == CHAOTIC:
        return None
    so = b.session_open
    idx = b.A["_index"]
    sess = b.A["session_open"]
    # bars of this session's first 30 minutes
    j0 = b.i
    while j0 > 0 and sess[j0 - 1] == so:
        j0 -= 1
    or_bars = [j for j in range(j0, b.i) if (idx[j] - so).total_seconds() < 30 * 60]
    if not or_bars:
        return None
    or_hi = max(b.A["high"][j] for j in or_bars)
    or_lo = min(b.A["low"][j] for j in or_bars)
    width = or_hi - or_lo
    atr_v = b.atr
    if not (0.5 * atr_v <= width <= 2.5 * atr_v):
        return None
    buf = 0.1 * atr_v
    prev_close = b.at("close", -1)
    # first close beyond the range only
    after = range(or_bars[-1] + 1, b.i)
    if b.close > or_hi + buf and prev_close <= or_hi + buf and b.htf_bias >= 0:
        if any(b.A["close"][j] > or_hi + buf for j in after):
            return None
        d, mid = Direction.BUY, (or_hi + or_lo) / 2
        stop = mid if b.close - mid >= MIN_STOP_ATR * atr_v else or_lo - 0.1 * atr_v
    elif b.close < or_lo - buf and prev_close >= or_lo - buf and b.htf_bias <= 0:
        if any(b.A["close"][j] < or_lo - buf for j in after):
            return None
        d, mid = Direction.SELL, (or_hi + or_lo) / 2
        stop = mid if mid - b.close >= MIN_STOP_ATR * atr_v else or_hi + 0.1 * atr_v
    else:
        return None
    if b.body_ratio < 0.5:
        return None
    reasons = ["First decisive close outside the session's opening range",
               f"Opening range {width / atr_v:.1f}x ATR (not too tight, not too wide)",
               "Higher timeframe not against the breakout"]
    return _make(b, market, "opening_range_breakout", d, stop, rr, reasons)


def level_sweep_reversal(b: Bar, market: str, rr: float) -> Setup | None:
    """Price runs the stops beyond a key level, then snaps back inside: fade the false break."""
    if b.regime == CHAOTIC:
        return None
    atr_v = b.atr
    rng = b.high - b.low
    if rng < 0.8 * atr_v:
        return None
    lv = {k: v for k, v in _levels(b).items() if k != "round"}
    best = None
    for name, L in lv.items():
        major = name in ("pdh", "pdl", "asia_h", "asia_l")
        if b.high > L + 0.05 * atr_v and b.close < L and b.upper_wick >= 0.5:
            d = Direction.SELL
        elif b.low < L - 0.05 * atr_v and b.close > L and b.lower_wick >= 0.5:
            d = Direction.BUY
        else:
            continue
        against_trend = (d is Direction.BUY and b.htf_bias == -1) or (d is Direction.SELL and b.htf_bias == 1)
        if against_trend and name not in ("pdh", "pdl"):
            continue  # only fade the trend at the strongest levels
        if b.regime in (TREND_UP, TREND_DOWN) and against_trend:
            continue
        if best is None or major:
            best = (name, L, d)
    if best is None:
        return None
    name, L, d = best
    stop = b.high + 0.2 * atr_v if d is Direction.SELL else b.low - 0.2 * atr_v
    label = {"pdh": "previous day high", "pdl": "previous day low", "asia_h": "Asian session high",
             "asia_l": "Asian session low", "swing_h": "swing high", "swing_l": "swing low"}[name]
    reasons = [f"Liquidity sweep of the {label} then a close back inside",
               f"Rejection wick {max(b.upper_wick, b.lower_wick):.0%} of the candle",
               f"Regime: {b.regime.replace('_', ' ')}"]
    return _make(b, market, "level_sweep_reversal", d, stop, rr, reasons, name)


def squeeze_breakout(b: Bar, market: str, rr: float) -> Setup | None:
    """Volatility contraction (Bollinger inside Keltner) released in the trend's direction."""
    if b.i < 2 or b.regime == CHAOTIC:
        return None
    n = int(b.at("squeeze_count", -1))
    if n < 6 or b.squeeze:
        return None
    atr_v = b.atr
    lo = b.A["low"][b.i - n:b.i].min()
    hi = b.A["high"][b.i - n:b.i].max()
    if b.close > b.bb_u and b.close > hi and b.htf_bias >= 0:
        d, stop = Direction.BUY, lo - 0.1 * atr_v
    elif b.close < b.bb_l and b.close < lo and b.htf_bias <= 0:
        d, stop = Direction.SELL, hi + 0.1 * atr_v
    else:
        return None
    if abs(b.close - stop) > MAX_STOP_ATR * atr_v:
        stop = b.close - d.sign * 1.5 * atr_v
    reasons = [f"Volatility squeeze for {n} bars, now released",
               "Close beyond the squeeze range and Bollinger band",
               "Breakout agrees with the higher timeframe"]
    return _make(b, market, "squeeze_breakout", d, stop, rr, reasons)


def h1_trend_breakout(b: Bar, market: str, rr: float) -> Setup | None:
    """Break of the 20-bar high (low) in the direction of the H4 trend.

    NOT validated. On HFM data Dec 2022 - Nov 2025 (H1 entry, H4 trend, 2-ATR stop, 3R target,
    day-end close) it averaged about -0.02R per trade after costs: roughly break-even, no proven
    edge. (An earlier, better-looking result came from a look-ahead bug, since fixed.)
    """
    if b.i < 21 or not _ok(float(b.dc_hi20), float(b.dc_lo20)):
        return None
    atr_v = b.atr
    if b.htf_bias == 1 and b.close > b.dc_hi20 and b.at("close", -1) <= b.at("dc_hi20", -1):
        d, stop = Direction.BUY, b.close - 2.0 * atr_v
        lvl = "20-bar high"
    elif b.htf_bias == -1 and b.close < b.dc_lo20 and b.at("close", -1) >= b.at("dc_lo20", -1):
        d, stop = Direction.SELL, b.close + 2.0 * atr_v
        lvl = "20-bar low"
    else:
        return None
    reasons = [f"Closed beyond the {lvl} - a fresh breakout",
               f"Higher-timeframe trend is {'up' if d is Direction.BUY else 'down'}",
               "Stop 2x ATR away; target 3R; closed by day end if neither is hit",
               "Experimental: roughly break-even in testing on HFM data - no proven edge"]
    return _make(b, market, "h1_trend_breakout", d, stop, rr, reasons)


ALL_STRATEGIES = {
    "h1_trend_breakout": h1_trend_breakout,
    "trend_pullback": trend_pullback,
    "opening_range_breakout": opening_range_breakout,
    "level_sweep_reversal": level_sweep_reversal,
    "squeeze_breakout": squeeze_breakout,
}

# Strategies that only look for setups inside the market's London/New York session window.
SESSION_ONLY = {"trend_pullback", "opening_range_breakout", "level_sweep_reversal", "squeeze_breakout"}

# No strategy has passed testing on HFM data. h1_trend_breakout is the default only because it
# was the least bad (about break-even); the M15 strategies lost clearly after costs.
VALIDATED_STRATEGIES: list[str] = []

PREFERRED_REGIMES = {
    "h1_trend_breakout": {TREND_UP, TREND_DOWN, TRANSITION},
    "trend_pullback": {TREND_UP, TREND_DOWN},
    "opening_range_breakout": {TREND_UP, TREND_DOWN, TRANSITION},
    "level_sweep_reversal": {RANGE, TRANSITION},
    "squeeze_breakout": {TRANSITION, RANGE, TREND_UP, TREND_DOWN},
}


# ---------------------------------------------------------------------------- scoring

def confluence(b: Bar, s: Setup) -> dict[str, float]:
    """Points (out of 100) for each factor professional day traders look for."""
    d = s.direction
    pts: dict[str, float] = {}
    pts["Higher-timeframe trend agrees"] = 20.0 if b.htf_bias == d.sign else (8.0 if b.htf_bias == 0 else 0.0)
    pts["Right strategy for the regime"] = 15.0 if b.regime in PREFERRED_REGIMES[s.strategy] else 0.0
    pts["At a key level"] = 15.0 if s.features.get("_level_hit") else 0.0
    mins = b.mins_in_session
    pts["Prime session time"] = 10.0 if 0 <= mins <= 120 else (5.0 if mins > 120 else 0.0)
    strong = b.body_ratio >= 0.5 and ((b.close > b.open) == (d is Direction.BUY))
    pts["Momentum candle"] = 10.0 if strong else 0.0
    va = b.vol_avg20
    pts["Above-average activity"] = 10.0 if _ok(va) and va > 0 and b.tick_volume > 1.2 * va else 0.0
    pts["Reward-to-risk"] = 10.0 if s.rr >= 2.5 else (5.0 if s.rr >= 2.0 else 0.0)
    obstacle = opposing_level(s.entry, d.sign, {k: v for k, v in _levels(b).items()})
    risk = s.risk_distance
    if obstacle is None:
        room = 10.0
    else:
        room_r = abs(obstacle - s.entry) / risk if risk else 0
        room = 10.0 if room_r >= s.rr else (5.0 if room_r >= 1.0 else 0.0)
        s.features["room_r"] = room_r
    pts["Clear room to target"] = room
    return pts


def features(b: Bar, s: Setup) -> dict[str, float]:
    """Numeric description of the setup for the pattern-learning model."""
    atr_v = float(b.atr) or 1e-9
    f = {
        "dir": float(s.direction.sign),
        "strategy": float(STRATEGY_IDS[s.strategy]),
        "regime": float(REGIME_IDS.get(b.regime, 3)),
        "htf_adx": float(b.htf_adx) if _ok(b.htf_adx) else 0.0,
        "htf_atr_pct": float(b.htf_atr_pct) if _ok(b.htf_atr_pct) else 50.0,
        "bias_align": float(b.htf_bias * s.direction.sign),
        "rsi": float(b.rsi) if _ok(b.rsi) else 50.0,
        "close_ema20_atr": float((b.close - b.ema20) / atr_v) * s.direction.sign,
        "ema_spread_atr": float((b.ema20 - b.ema50) / atr_v) * s.direction.sign,
        "stop_atr": float(s.risk_distance / atr_v),
        "body_ratio": float(b.body_ratio),
        "vol_ratio": float(b.tick_volume / b.vol_avg20) if _ok(b.vol_avg20) and b.vol_avg20 > 0 else 1.0,
        "mins_in_session": float(b.mins_in_session),
        "hour_utc": float(b.A["_index"][b.i].hour),
        "dow": float(b.A["_index"][b.i].day_of_week),
        "room_r": float(s.features.get("room_r", 5.0)),
        "level_hit": float(s.features.get("_level_hit", 0.0)),
        "spread_risk": float(b.spread * b.A["_point"] / s.risk_distance) if s.risk_distance else 0.0,
        "squeeze_len": float(b.at("squeeze_count", -1)) if b.i > 0 else 0.0,
    }
    for k, v in f.items():
        if not math.isfinite(v):
            f[k] = 0.0
    return f


def frame_arrays(df: pd.DataFrame, point: float) -> dict:
    A = {c: df[c].to_numpy() for c in df.columns}
    A["_index"] = df.index
    A["_point"] = point
    return A


def find_setups(A: dict, i: int, market: str, rr: float, strategies=None) -> list[Setup]:
    """All setups on bar i, scored on confluence.

    No new trades after the day-end time. Session-only strategies also skip bars outside the
    market's active session window.
    """
    b = Bar(A, i)
    if A["day_end"][i]:
        return []
    if not _ok(float(b.atr), float(b.ema50)) or b.atr <= 0 or not isinstance(b.regime, str):
        return []
    out = []
    for name, fn in ALL_STRATEGIES.items():
        if strategies and name not in strategies:
            continue
        if name in SESSION_ONLY and not A["in_session"][i]:
            continue
        s = fn(b, market, rr)
        if s is None:
            continue
        s.confluence = confluence(b, s)
        s.score = float(sum(s.confluence.values()))
        s.features = {**features(b, s), "_level_hit": s.features.get("_level_hit", 0.0)}
        out.append(s)
    return out


def scan_frame(df: pd.DataFrame, market: str, point: float, rr: float = 2.0,
               start: int = 60, strategies=None) -> list[tuple[int, Setup]]:
    """Every setup across a frame (used by the backtester). One per bar: the best-scoring."""
    A = frame_arrays(df, point)
    out = []
    for i in range(start, len(df)):
        ss = find_setups(A, i, market, rr, strategies)
        if ss:
            out.append((i, max(ss, key=lambda s: s.score)))
    return out


def model_score(prob: float) -> float:
    """Map the model's probability of reaching 1R into 0-100."""
    return float(np.clip((prob - 0.35) / 0.30, 0, 1) * 100)


def final_score(conf_score: float, prob: float | None) -> float:
    return conf_score if prob is None else 0.5 * conf_score + 0.5 * model_score(prob)
