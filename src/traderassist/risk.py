"""Position sizing and pre-trade checks. Nothing reaches the broker without passing here."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import pandas as pd

from .config import Settings
from .models import AccountInfo, AccountKind, Direction, OrderPlan, Position, Quote, Setup, SymbolSpec


@dataclass
class RiskState:
    """Today's trading activity, used by the daily limits."""
    day_start_balance: float
    realized_today: float = 0.0          # closed P&L today (account currency)
    trades_today: int = 0
    consecutive_losses: int = 0
    open_risk_money: float = 0.0          # money at risk across open app positions
    open_positions: list[Position] = field(default_factory=list)


@dataclass
class CheckResult:
    ok: bool
    reasons: list[str] = field(default_factory=list)

    def fail(self, msg: str) -> "CheckResult":
        self.ok = False
        self.reasons.append(msg)
        return self


def floor_to_step(volume: float, step: float) -> float:
    """Round a lot size DOWN to the broker's volume step (never round risk up)."""
    if step <= 0:
        return volume
    decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    steps = math.floor(volume / step + 1e-9)
    return round(steps * step, decimals + 2)


def size_position(risk_money: float, loss_per_lot: float, spec: SymbolSpec) -> float:
    """Lots such that hitting the stop loses at most risk_money. Returns 0 if below the minimum."""
    if risk_money <= 0 or loss_per_lot <= 0:
        return 0.0
    lots = floor_to_step(risk_money / loss_per_lot, spec.volume_step)
    lots = min(lots, spec.volume_max)
    if lots < spec.volume_min - 1e-12:
        return 0.0
    return lots


def effective_risk_pct(settings: Settings, live: bool, state: RiskState) -> float:
    pct = settings.risk_pct(live)
    if settings.losing_streak_reduce_after and state.consecutive_losses >= settings.losing_streak_reduce_after:
        pct /= 2  # cut size during a losing streak
    return pct


def daily_limits(settings: Settings, state: RiskState, equity_floating: float = 0.0) -> CheckResult:
    """Checks that apply to any new trade today."""
    r = CheckResult(True)
    limit = state.day_start_balance * settings.daily_loss_limit_pct / 100
    loss_today = -(state.realized_today + min(equity_floating, 0.0))
    if loss_today >= limit:
        r.fail(f"Daily loss limit reached ({settings.daily_loss_limit_pct:.1f}% = {limit:.2f}). "
               "No new trades until tomorrow.")
    if state.trades_today >= settings.max_trades_per_day:
        r.fail(f"Maximum {settings.max_trades_per_day} trades per day reached.")
    if len(state.open_positions) >= settings.max_open_positions:
        r.fail(f"Maximum {settings.max_open_positions} open positions reached.")
    return r


def correlation_conflict(symbol: str, direction: Direction, open_positions: list[Position],
                         returns: pd.DataFrame | None, threshold: float) -> str | None:
    """Return a message if the new trade is effectively the same bet as an open one."""
    if returns is None or symbol not in returns:
        return None
    for p in open_positions:
        if p.symbol == symbol:
            return f"Already have an open {symbol} position."
        if p.symbol not in returns:
            continue
        pair = returns[[symbol, p.symbol]].dropna()
        if len(pair) < 50:
            continue
        c = pair[symbol].corr(pair[p.symbol])
        same_bet = (c >= threshold and p.direction == direction) or \
                   (c <= -threshold and p.direction != direction)
        if same_bet:
            return (f"{symbol} moves with {p.symbol} (correlation {c:+.2f}); this would double the "
                    f"same bet as your open {p.direction.value} {p.symbol}.")
    return None


def plan_order(setup: Setup, quote: Quote, spec: SymbolSpec, account: AccountInfo,
               settings: Settings, state: RiskState, loss_per_lot_fn,
               margin_fn=None, returns: pd.DataFrame | None = None) -> tuple[OrderPlan | None, CheckResult]:
    """Size and validate a setup against the current price. Returns (plan or None, checks)."""
    r = daily_limits(settings, state, account.equity - account.balance)
    live = account.kind is AccountKind.LIVE
    d = setup.direction

    if not spec.trade_allowed:
        r.fail(f"Trading {spec.name} is not allowed on this account right now.")

    entry = quote.ask if d is Direction.BUY else quote.bid
    stop = spec.round_price(setup.stop)

    # The stop sits at a structural level; it must still be on the correct side of price.
    if (d is Direction.BUY and stop >= entry) or (d is Direction.SELL and stop <= entry):
        return None, r.fail("Price has moved past the stop-loss - setup no longer valid.")

    # Price must not have drifted far from where the signal was generated.
    drift_r = abs(entry - setup.entry) / setup.risk_distance if setup.risk_distance else 99
    if drift_r > 0.3:
        r.fail(f"Price has moved {drift_r:.1f}R away from the signal - setup expired.")

    risk_dist = abs(entry - stop)
    if risk_dist <= 0:
        return None, r.fail("Stop-loss distance is zero.")
    # Target re-measured from the actual entry so the planned reward-to-risk is kept.
    target = spec.round_price(entry + d.sign * setup.rr * risk_dist)

    # Broker minimum distance for stops (stops_level, in points) + spread margin.
    min_dist = spec.stops_level * spec.point
    if min_dist and (risk_dist < min_dist or abs(target - entry) < min_dist):
        r.fail(f"Stop or target closer than the broker minimum ({spec.stops_level} points).")

    # R:R re-checked at the actual entry price (price may have moved since the signal).
    rr = abs(target - entry) / risk_dist
    if rr < settings.min_rr - 0.02:   # small tolerance for price rounding to the tick size
        r.fail(f"Reward-to-risk at current price is {rr:.2f}, below the minimum {settings.min_rr:.1f}.")

    spread = quote.ask - quote.bid
    if spread > settings.max_spread_to_stop * risk_dist:
        r.fail(f"Spread is too wide right now ({spread / risk_dist:.0%} of the stop distance).")

    conflict = correlation_conflict(setup.symbol, d, state.open_positions, returns,
                                    settings.correlation_threshold)
    if conflict:
        r.fail(conflict)

    risk_pct = effective_risk_pct(settings, live, state)
    risk_money = account.balance * risk_pct / 100
    max_open_money = account.balance * settings.max_open_risk_pct / 100
    if state.open_risk_money + risk_money > max_open_money + 1e-9:
        risk_money = max_open_money - state.open_risk_money
        if risk_money <= 0:
            r.fail(f"Total open risk already at the {settings.max_open_risk_pct:.1f}% cap.")

    lpl = loss_per_lot_fn(setup.symbol, d, entry, stop)
    volume = size_position(risk_money, lpl, spec) if risk_money > 0 else 0.0
    if volume <= 0 and r.ok:
        min_risk = lpl * spec.volume_min
        r.fail(f"Account too small for this stop: the minimum lot ({spec.volume_min}) would risk "
               f"{min_risk:.2f} {account.currency}, more than the allowed {risk_money:.2f}.")

    actual_risk = volume * lpl
    if volume > 0 and margin_fn is not None:
        need = margin_fn(setup.symbol, d, volume, entry)
        if need > account.margin_free * 0.9:
            r.fail(f"Not enough free margin ({need:.2f} needed, {account.margin_free:.2f} free).")

    if not r.ok:
        return None, r
    plan = OrderPlan(setup=setup, volume=volume, entry=entry, stop=stop, target=target,
                     risk_money=actual_risk, risk_pct=actual_risk / account.balance * 100,
                     account_kind=account.kind)
    return plan, r


def position_risk(p: Position, loss_per_lot_fn) -> float:
    """Money still at risk on an open position (0 once the stop is at or beyond break-even)."""
    if not p.sl:
        return float("inf")
    if (p.direction is Direction.BUY and p.sl >= p.open_price) or \
       (p.direction is Direction.SELL and p.sl <= p.open_price):
        return 0.0
    return loss_per_lot_fn(p.symbol, p.direction, p.open_price, p.sl) * p.volume
