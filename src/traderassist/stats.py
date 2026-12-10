"""Performance statistics shared by the journal, backtester and dashboard."""
from __future__ import annotations

import math

import pandas as pd


def max_drawdown(pnl: pd.Series, start_balance: float = 0.0) -> tuple[float, float]:
    """Largest peak-to-trough fall of the cumulative P&L. Returns (money, percent of peak equity)."""
    if pnl.empty:
        return 0.0, 0.0
    equity = start_balance + pnl.cumsum()
    peak = equity.cummax()
    if start_balance:
        peak = peak.clip(lower=start_balance)
    dd = peak - equity
    i = dd.idxmax()
    money = float(dd.max())
    pct = float(money / peak[i] * 100) if start_balance and peak[i] > 0 else 0.0
    return money, pct


def longest_losing_streak(pnl: pd.Series) -> int:
    best = cur = 0
    for v in pnl:
        cur = cur + 1 if v < 0 else 0
        best = max(best, cur)
    return best


def summarize(pnl: pd.Series, r: pd.Series | None = None, start_balance: float = 0.0) -> dict:
    """pnl: net profit per closed trade in time order; r: R-multiple per trade."""
    n = int(len(pnl))
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    gross_win = float(wins.sum())
    gross_loss = float(-losses.sum())
    dd_money, dd_pct = max_drawdown(pnl, start_balance)
    out = {
        "trades": n,
        "wins": int(len(wins)),
        "losses": int(len(losses)),
        "win_rate": float(len(wins) / n * 100) if n else 0.0,
        "net_profit": float(pnl.sum()),
        "avg_win": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss": float(losses.mean()) if len(losses) else 0.0,
        "profit_factor": (gross_win / gross_loss) if gross_loss > 0 else (math.inf if gross_win > 0 else 0.0),
        "max_drawdown": dd_money,
        "max_drawdown_pct": dd_pct,
        "longest_losing_streak": longest_losing_streak(pnl),
    }
    if r is not None and len(r):
        out["avg_r"] = float(r.mean())
        out["total_r"] = float(r.sum())
    else:
        out["avg_r"] = out["total_r"] = 0.0
    return out


def fmt_pf(pf: float) -> str:
    return "∞" if math.isinf(pf) else f"{pf:.2f}"
