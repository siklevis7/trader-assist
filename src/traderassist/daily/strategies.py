"""Once-a-day strategies and the simulator that follows them exactly.

How every strategy works, and how the user follows it:
  * After a market closes, the strategy looks at that day's completed price bar.
  * If it decides to buy, sell or close, the order is placed at the NEXT day's opening price.
  * A protective stop loss (for the strategies that use one) closes the trade during the day if the
    price reaches it - at the stop price, or at the opening price if the market jumps past it.
  * One trade at a time per market and strategy.

The same rule code produces both the historical trades (what would have happened) and today's
instructions (what to do now), so the two can never disagree.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..analysis.indicators import atr, bollinger, ema, rsi, sma
from ..short_effects import FOMC_DATES
from .markets import CostModel, Market

FOMC = sorted(pd.Timestamp(d) for d in FOMC_DATES)
FOMC_SET = set(FOMC)


# ----------------------------------------------------------------------------- price preparation
def _next_date(d: pd.Timestamp, weekends: bool) -> pd.Timestamp:
    """Estimated next trading date (used only after the newest bar, where the real one is unknown)."""
    nd = d + pd.Timedelta(days=1)
    if not weekends:
        while nd.weekday() >= 5:
            nd += pd.Timedelta(days=1)
    return nd


def prepare(df: pd.DataFrame, weekends: bool = False) -> dict:
    """Daily OHLC frame (any DatetimeIndex) -> arrays + indicators + calendar facts.

    Every indicator at bar i uses only prices up to and including bar i.
    """
    d = df[["open", "high", "low", "close"]].astype(float)
    dates = pd.DatetimeIndex(d.index)
    if dates.tz is not None:
        dates = dates.tz_convert(None)
    dates = dates.normalize()
    c = d["close"]
    A = {k: d[k].to_numpy() for k in ("open", "high", "low", "close")}
    A["dates"] = dates
    A["n"] = len(d)
    A["atr20"] = atr(d, 20).to_numpy()
    for n in (10, 20, 55):
        A[f"hi{n}"] = d["high"].rolling(n).max().shift(1).to_numpy()   # previous n days only
        A[f"lo{n}"] = d["low"].rolling(n).min().shift(1).to_numpy()
    A["ema50"] = ema(c, 50).to_numpy()
    A["ema200"] = ema(c, 200).to_numpy()
    A["sma5"] = sma(c, 5).to_numpy()
    A["sma200"] = sma(c, 200).to_numpy()
    A["rsi2"] = rsi(c, 2).to_numpy()
    bb = bollinger(c, 20, 2.0)
    A["bb_lower"], A["bb_mid"] = bb["lower"].to_numpy(), bb["mid"].to_numpy()
    A["ret252"] = (c / c.shift(252) - 1).to_numpy()

    # calendar: the next (and next-but-one) trading date. Within history the real next bar is used
    # (trading calendars are known in advance); after the newest bar it is estimated.
    n = len(d)
    if n:
        e1 = _next_date(dates[-1], weekends)
        ext = list(dates) + [e1, _next_date(e1, weekends)]
    else:
        ext = []
    nxt, nxt2 = pd.DatetimeIndex(ext[1:n + 1]), pd.DatetimeIndex(ext[2:n + 2])
    A["next"], A["next2"] = nxt, nxt2
    months = dates.month.to_numpy()
    A["month"] = months
    A["month_end"] = nxt.month.to_numpy() != months
    A["day_before_month_end"] = (nxt.month.to_numpy() == months) & (nxt2.month.to_numpy() != months)
    ym = dates.year.to_numpy() * 12 + months
    A["day_of_month"] = pd.Series(ym).groupby(ym).cumcount().to_numpy() + 1
    A["fomc_day"] = np.array([x in FOMC_SET for x in dates], bool)
    A["fomc_in_2"] = np.array([x in FOMC_SET for x in nxt2], bool)
    return A


def _ok(*vals) -> bool:
    return all(np.isfinite(v) for v in vals)


def _p(x: float) -> str:
    """Price formatted with sensible decimals."""
    if not np.isfinite(x):
        return "-"
    ax = abs(x)
    dec = 2 if ax >= 100 else 4 if ax >= 1 else 5 if ax >= 0.01 else 8
    return f"{x:,.{dec}f}"


def _d(ts) -> str:
    return pd.Timestamp(ts).strftime("%a %d %b %Y")


# ----------------------------------------------------------------------------- strategies
@dataclass
class Position:
    sign: int
    entry_i: int
    stop: float | None


class Strategy:
    key = ""
    name = ""
    one_line = ""          # what it is, in one sentence
    rules = ""             # the exact rules in everyday words
    source = ""            # who published / popularised it
    can_sell = False
    stop_atr: float | None = None
    benchmark = False

    def entry(self, A: dict, i: int) -> int:          # +1 buy, -1 sell, 0 nothing (decided at close i)
        return 0

    def exit(self, A: dict, i: int, pos: Position) -> bool:   # close at the next open?
        return False

    def stop(self, A: dict, i: int, sign: int) -> float | None:
        if self.stop_atr is None or not _ok(A["atr20"][i]):
            return None
        return float(A["close"][i] - sign * self.stop_atr * A["atr20"][i])

    def waiting(self, A: dict, i: int) -> str:        # what it is waiting for (no trade open)
        return "Waiting for its next signal."

    def exit_rule(self, A: dict, i: int, pos: Position) -> str:   # when the open trade will close
        return ""


class BuyAndHold(Strategy):
    key, name = "buy_hold", "Just buy and hold"
    one_line = "Buy once and keep it. Used as the yardstick: a strategy is only worth the effort if it beats this."
    rules = ("Buy on the first day and never sell. There is no stop loss.\n\n"
             "This is not really a trading strategy. It is here so you can compare: if a strategy makes less "
             "than simply buying and keeping the market, it is not worth following.")
    source = "The standard comparison used by every investment study"
    benchmark = True

    def entry(self, A, i):
        return 1 if i == 0 else 0

    def exit_rule(self, A, i, pos):
        return "Never: this one just keeps holding."


class Turtle(Strategy):
    can_sell = True
    stop_atr = 2.0

    def __init__(self, n_in: int, n_out: int):
        self.n_in, self.n_out = n_in, n_out
        self.key = f"turtle_{n_in}_{n_out}"
        self.name = f"{n_in}-day breakout (Turtle rules)"
        self.one_line = (f"Buy when the price reaches a new {n_in}-day high, sell when it reaches a new {n_in}-day low, "
                         "and ride the trend.")
        self.rules = (f"BUY when the day closes above the highest price of the previous {n_in} days.\n"
                      f"SELL (bet on a fall) when the day closes below the lowest price of the previous {n_in} days.\n\n"
                      f"CLOSE a buy when the day closes below the lowest price of the previous {n_out} days "
                      f"(for a sell: above the highest price of the previous {n_out} days).\n\n"
                      "STOP LOSS: 2 times the average daily price movement (ATR) away from the entry.")
        self.source = "Richard Dennis and William Eckhardt's 'Turtle Traders', 1983"

    def entry(self, A, i):
        if i < 1:
            return 0
        c, hi, lo = A["close"], A[f"hi{self.n_in}"], A[f"lo{self.n_in}"]
        if not _ok(hi[i], lo[i], hi[i - 1], lo[i - 1]):
            return 0
        if c[i] > hi[i] and c[i - 1] <= hi[i - 1]:
            return 1
        if c[i] < lo[i] and c[i - 1] >= lo[i - 1]:
            return -1
        return 0

    def exit(self, A, i, pos):
        lo, hi = A[f"lo{self.n_out}"][i], A[f"hi{self.n_out}"][i]
        return bool(A["close"][i] < lo) if pos.sign > 0 else bool(A["close"][i] > hi)

    def waiting(self, A, i):
        hi, lo = A[f"hi{self.n_in}"][i], A[f"lo{self.n_in}"][i]
        hi_n = max(hi, A["high"][i]) if _ok(hi) else np.nan
        lo_n = min(lo, A["low"][i]) if _ok(lo) else np.nan
        return (f"Waiting for a day to close above {_p(hi_n)} (the {self.n_in}-day high) to BUY, "
                f"or below {_p(lo_n)} (the {self.n_in}-day low) to SELL. Last close: {_p(A['close'][i])}.")

    def exit_rule(self, A, i, pos):
        if pos.sign > 0:
            lvl = min(A[f"lo{self.n_out}"][i], A["low"][i])
            return f"Close it after a day that ends below {_p(lvl)} (the {self.n_out}-day low)."
        lvl = max(A[f"hi{self.n_out}"][i], A["high"][i])
        return f"Close it after a day that ends above {_p(lvl)} (the {self.n_out}-day high)."


class GoldenCross(Strategy):
    key, name = "golden_cross", "Golden cross (50/200-day averages)"
    one_line = "Buy when the 50-day average price crosses above the 200-day average; sell when it crosses below."
    rules = ("The 50-day average is the typical price of the last 50 days, the 200-day average the typical price "
             "of the last 200 days (exponential averages).\n\n"
             "BUY when the 50-day average crosses ABOVE the 200-day average (a 'golden cross').\n"
             "SELL when it crosses BELOW (a 'death cross').\n"
             "CLOSE the trade when the averages cross back; the opposite trade is opened at the same time.\n\n"
             "STOP LOSS: 3 times the average daily price movement (ATR) away from the entry.")
    source = "A classic of technical analysis, widely followed since the 1960s"
    can_sell = True
    stop_atr = 3.0

    def entry(self, A, i):
        if i < 1:
            return 0
        f, s = A["ema50"], A["ema200"]
        if not _ok(f[i], s[i], f[i - 1], s[i - 1]):
            return 0
        if f[i] > s[i] and f[i - 1] <= s[i - 1]:
            return 1
        if f[i] < s[i] and f[i - 1] >= s[i - 1]:
            return -1
        return 0

    def exit(self, A, i, pos):
        f, s = A["ema50"][i], A["ema200"][i]
        return bool(f < s) if pos.sign > 0 else bool(f > s)

    def waiting(self, A, i):
        f, s = A["ema50"][i], A["ema200"][i]
        if not _ok(f, s):
            return "Needs at least 200 days of prices before it can give a signal."
        side = "above" if f > s else "below"
        want = "crosses below it (then SELL)" if f > s else "crosses above it (then BUY)"
        return (f"The 50-day average ({_p(f)}) is {side} the 200-day average ({_p(s)}). "
                f"Waiting until it {want}. It does not re-enter in the middle of a trend after a stop loss.")

    def exit_rule(self, A, i, pos):
        return ("Close it when the 50-day average crosses back " + ("below" if pos.sign > 0 else "above")
                + f" the 200-day average (now {_p(A['ema50'][i])} vs {_p(A['ema200'][i])}).")


class Momentum12m(Strategy):
    key, name = "momentum_12m", "12-month trend (time-series momentum)"
    one_line = "Once a month: if the price is higher than a year ago, be buying; if lower, be selling."
    rules = ("Checked once a month, on the last trading day of the month.\n\n"
             "If the price is HIGHER than 12 months (252 trading days) ago: BUY (or keep the buy).\n"
             "If it is LOWER: SELL (or keep the sell).\n"
             "When the answer changes, close the trade and open the opposite one at the next opening price.\n\n"
             "STOP LOSS: 3 times the average daily price movement (ATR) away from the entry. After a stop loss "
             "it waits for the next month-end check.")
    source = "Moskowitz, Ooi & Pedersen, 'Time Series Momentum', 2012"
    can_sell = True
    stop_atr = 3.0

    def entry(self, A, i):
        r = A["ret252"][i]
        if not A["month_end"][i] or not _ok(r):
            return 0
        return 1 if r > 0 else -1

    def exit(self, A, i, pos):
        r = A["ret252"][i]
        return bool(A["month_end"][i] and _ok(r) and (r > 0) != (pos.sign > 0))

    def waiting(self, A, i):
        r = A["ret252"][i]
        if not _ok(r):
            return "Needs at least one year of prices before it can give a signal."
        return (f"Checks again on the last trading day of the month. Right now the price is "
                f"{r * 100:+.1f}% compared with a year ago, so that check would say "
                f"{'BUY' if r > 0 else 'SELL'}.")

    def exit_rule(self, A, i, pos):
        r = A["ret252"][i]
        return (f"Re-checked on the last trading day of each month: it closes if the price is then "
                f"{'lower' if pos.sign > 0 else 'higher'} than a year earlier (now {r * 100:+.1f}%).")


class TrendFilter200(Strategy):
    key, name = "ma200_filter", "200-day average filter (monthly)"
    one_line = "Once a month: own the market while its price is above its 200-day average, otherwise stay out."
    rules = ("Checked once a month, on the last trading day of the month.\n\n"
             "If the price is ABOVE its 200-day average (the simple average of the last 200 closing prices): "
             "BUY, or keep holding.\n"
             "If it is BELOW: CLOSE the trade and stay out (in cash).\n"
             "It never sells short. No stop loss: it only acts at month end.")
    source = "Mebane Faber, 'A Quantitative Approach to Tactical Asset Allocation', 2007"

    def entry(self, A, i):
        s = A["sma200"][i]
        return 1 if A["month_end"][i] and _ok(s) and A["close"][i] > s else 0

    def exit(self, A, i, pos):
        s = A["sma200"][i]
        return bool(A["month_end"][i] and _ok(s) and A["close"][i] < s)

    def waiting(self, A, i):
        s = A["sma200"][i]
        if not _ok(s):
            return "Needs at least 200 days of prices before it can give a signal."
        side = "above" if A["close"][i] > s else "below"
        return (f"Checks on the last trading day of the month. The price ({_p(A['close'][i])}) is {side} "
                f"its 200-day average ({_p(s)}), so that check would say {'BUY' if side == 'above' else 'stay out'}.")

    def exit_rule(self, A, i, pos):
        return (f"Re-checked on the last trading day of each month: it closes if the price is then below its "
                f"200-day average (now {_p(A['sma200'][i])}).")


class RSI2Dip(Strategy):
    key, name = "rsi2_dip", "RSI(2) dip buying"
    one_line = "In a rising market, buy after a sharp 1-2 day drop and sell as soon as it bounces."
    rules = ("RSI(2) is a 0-100 score of the last two days' moves: below 10 means the price just fell sharply.\n\n"
             "BUY when RSI(2) closes below 10 AND the price is above its 200-day average (so the long-term trend is up).\n"
             "CLOSE when the day closes above the 5-day average price (the bounce).\n"
             "It never sells short and uses no stop loss (the original rules found stops hurt results).")
    source = "Larry Connors & Cesar Alvarez, 'Short Term Trading Strategies That Work', 2008"

    def entry(self, A, i):
        r, s = A["rsi2"][i], A["sma200"][i]
        return 1 if _ok(r, s) and r < 10 and A["close"][i] > s else 0

    def exit(self, A, i, pos):
        s5 = A["sma5"][i]
        return bool(_ok(s5) and A["close"][i] > s5)

    def waiting(self, A, i):
        r, s = A["rsi2"][i], A["sma200"][i]
        if not _ok(r, s):
            return "Needs at least 200 days of prices before it can give a signal."
        trend = "above" if A["close"][i] > s else "below"
        return (f"Waiting for a sharp dip: RSI(2) is {r:.0f} (needs to close below 10) and the price is {trend} its "
                f"200-day average ({_p(s)}){'' if trend == 'above' else ' - it only buys when the price is above it'}.")

    def exit_rule(self, A, i, pos):
        return f"Close it after a day that ends above the 5-day average price (now {_p(A['sma5'][i])})."


class BollingerBounce(Strategy):
    key, name = "bollinger_bounce", "Bollinger band bounce"
    one_line = "Buy when the price falls unusually far below its 20-day average, sell when it returns to the average."
    rules = ("The Bollinger bands are lines 2 standard deviations above and below the 20-day average price. "
             "The price usually stays between them.\n\n"
             "BUY when the day closes below the lower band (an unusually big drop).\n"
             "CLOSE when the day closes above the 20-day average (the middle line).\n"
             "It never sells short and uses no stop loss.")
    source = "John Bollinger, 1980s; a common mean-reversion setup"

    def entry(self, A, i):
        lb = A["bb_lower"][i]
        return 1 if _ok(lb) and A["close"][i] < lb else 0

    def exit(self, A, i, pos):
        m = A["bb_mid"][i]
        return bool(_ok(m) and A["close"][i] > m)

    def waiting(self, A, i):
        lb = A["bb_lower"][i]
        if not _ok(lb):
            return "Needs at least 20 days of prices before it can give a signal."
        return f"Waiting for a day to close below {_p(lb)} (the lower Bollinger band). Last close: {_p(A['close'][i])}."

    def exit_rule(self, A, i, pos):
        return f"Close it after a day that ends above the 20-day average (now {_p(A['bb_mid'][i])})."


class TurnOfMonth(Strategy):
    key, name = "turn_of_month", "Turn of the month"
    one_line = "Buy just before a new month starts and sell a few days into it, when new savings flow into markets."
    rules = ("BUY at the opening price of the LAST trading day of the month.\n"
             "CLOSE at the opening price of the 4th trading day of the new month (after 3 full days).\n"
             "Then wait for the next month. It never sells short and uses no stop loss.\n\n"
             "Why it might work: salaries and pension contributions are often invested around the start of the month.")
    source = "Lakonishok & Smidt 1988; Ariel 1987"

    def entry(self, A, i):
        return 1 if A["day_before_month_end"][i] else 0

    def exit(self, A, i, pos):
        return bool(A["month"][i] != A["month"][pos.entry_i] and A["day_of_month"][i] >= 3)

    def waiting(self, A, i):
        d = A["dates"][i]
        last = (d + pd.offsets.BMonthEnd(0)) if d != d + pd.offsets.BMonthEnd(0) else d + pd.offsets.BMonthEnd(1)
        return f"Next buy: at the opening price on the last trading day of the month (around {_d(last)})."

    def exit_rule(self, A, i, pos):
        return "Close it at the opening price on the 4th trading day of the new month."


class SellInMay(Strategy):
    key, name = "sell_in_may", "Sell in May (Halloween effect)"
    one_line = "Own the market from November to April and stay out from May to October."
    rules = ("BUY at the first opening price of November (decided on the last trading day of October).\n"
             "CLOSE at the first opening price of May (decided on the last trading day of April).\n"
             "Stay out from May to October. It never sells short and uses no stop loss.")
    source = "Bouman & Jacobsen, 'The Halloween Indicator', 2002"

    def entry(self, A, i):
        return 1 if A["month_end"][i] and A["month"][i] == 10 else 0

    def exit(self, A, i, pos):
        return bool(A["month_end"][i] and A["month"][i] == 4)

    def waiting(self, A, i):
        d = A["dates"][i]
        yr = d.year if d.month < 11 else d.year + 1
        return f"Out of the market until November. Next buy: first opening price of November {yr}."

    def exit_rule(self, A, i, pos):
        return "Close it at the first opening price of May."


class PreFed(Strategy):
    key, name = "pre_fed", "Before US central bank meetings"
    one_line = "Buy the day before each US Federal Reserve decision and sell the day after."
    rules = ("The US central bank (the Fed) announces interest-rate decisions 8 times a year, on known dates. "
             "Studies found US shares tend to rise in the hours before these announcements.\n\n"
             "BUY at the opening price on the trading day BEFORE a Fed decision day.\n"
             "CLOSE at the opening price on the trading day AFTER the decision.\n"
             "It never sells short and uses no stop loss. The effect was found in US shares; other markets are "
             "shown for comparison. The meeting calendar used starts in 2017.")
    source = "Lucca & Moench, 'The Pre-FOMC Announcement Drift', 2015 (daily version)"

    def entry(self, A, i):
        return 1 if A["fomc_in_2"][i] else 0

    def exit(self, A, i, pos):
        return bool(A["fomc_day"][i] or i - pos.entry_i >= 2)

    def waiting(self, A, i):
        d = A["dates"][i]
        nxt = next((f for f in FOMC if f > d), None)
        if nxt is None:
            return "No upcoming Fed meeting date is known to this version of the app."
        before = nxt - pd.offsets.BDay(1)
        return f"Next Fed decision: {_d(nxt)}. Buy at the opening price on {_d(before)}."

    def exit_rule(self, A, i, pos):
        return "Close it at the opening price on the trading day after the Fed decision."


STRATEGIES: list[Strategy] = [BuyAndHold(), Turtle(55, 20), Turtle(20, 10), GoldenCross(), Momentum12m(),
                              TrendFilter200(), RSI2Dip(), BollingerBounce(), TurnOfMonth(), SellInMay(), PreFed()]
BY_KEY = {s.key: s for s in STRATEGIES}


# ----------------------------------------------------------------------------- simulator
@dataclass
class Trade:
    strategy: str
    ticker: str
    sign: int                 # +1 buy, -1 sell
    signal_date: pd.Timestamp
    entry_i: int
    entry_date: pd.Timestamp
    entry_price: float        # market price you got in at (before costs)
    stop: float | None
    exit_i: int
    exit_date: pd.Timestamp | None
    exit_price: float         # market price you got out at (or the latest price if still open)
    reason: str               # RULE / STOP / OPEN
    ret: float                # result as a fraction of the amount put in, after all costs

    @property
    def is_open(self) -> bool:
        return self.reason == "OPEN"

    @property
    def direction(self) -> str:
        return "BUY" if self.sign > 0 else "SELL"


@dataclass
class Today:
    """What the strategy says to do after the newest completed day."""
    action: str                      # NEW / CLOSE / REVERSE / HOLD / WAIT
    sign: int = 0                    # direction of the NEW trade (or of the held trade)
    stop: float | None = None        # stop loss for the NEW trade
    last_close: float = np.nan
    last_date: pd.Timestamp | None = None
    next_date: pd.Timestamp | None = None
    open_trade: Trade | None = None
    stopped_today: Trade | None = None
    explain: str = ""


@dataclass
class SimResult:
    strategy: Strategy
    market: Market
    trades: list[Trade] = field(default_factory=list)
    today: Today | None = None


def trade_return(cost: CostModel, sign: int, entry: float, exit_: float, days: float) -> float:
    e, x = cost.entry_net(entry, sign), cost.exit_net(exit_, sign)
    return sign * (x - e) / e + cost.financing(sign, days)


def simulate(A: dict, strat: Strategy, market: Market) -> SimResult:
    o, h, l, c = A["open"], A["high"], A["low"], A["close"]
    dates, n = A["dates"], A["n"]
    cost = market.costs
    res = SimResult(strat, market)
    pos: Position | None = None
    pend_entry, pend_stop, pend_signal_i = 0, None, -1
    pend_exit = False
    stopped_today = None

    def close(i: int, px: float, reason: str):
        nonlocal pos
        days = (dates[i] - dates[pos.entry_i]).days
        sig_i = pos_signal[0]
        res.trades.append(Trade(strat.key, market.ticker, pos.sign, dates[sig_i], pos.entry_i, dates[pos.entry_i],
                                float(o[pos.entry_i]), pos.stop, i, dates[i], float(px), reason,
                                trade_return(cost, pos.sign, o[pos.entry_i], px, days)))
        pos = None

    pos_signal = [0]
    for i in range(n):
        stopped_today = None
        if pend_exit and pos is not None:
            close(i, o[i], "RULE")
        pend_exit = False
        if pend_entry:
            pos = Position(pend_entry, i, pend_stop)
            pos_signal[0] = pend_signal_i
            pend_entry, pend_stop = 0, None
        # protective stop during the day
        if pos is not None and pos.stop is not None:
            if pos.sign > 0 and l[i] <= pos.stop:
                close(i, min(o[i], pos.stop), "STOP")
                stopped_today = res.trades[-1]
            elif pos.sign < 0 and h[i] >= pos.stop:
                close(i, max(o[i], pos.stop), "STOP")
                stopped_today = res.trades[-1]
        # decisions at the close of day i (acted on at the next open)
        if pos is not None:
            if strat.exit(A, i, pos):
                pend_exit = True
                e = strat.entry(A, i)
                if e and e != pos.sign:
                    pend_entry, pend_stop, pend_signal_i = e, strat.stop(A, i, e), i
        else:
            e = strat.entry(A, i)
            if e and (e > 0 or strat.can_sell):
                pend_entry, pend_stop, pend_signal_i = e, strat.stop(A, i, e), i

    if n == 0:
        res.today = Today("WAIT", explain="No prices available yet.")
        return res
    last = n - 1
    open_trade = None
    if pos is not None:
        days = (dates[last] - dates[pos.entry_i]).days
        open_trade = Trade(strat.key, market.ticker, pos.sign, dates[pos_signal[0]], pos.entry_i,
                           dates[pos.entry_i], float(o[pos.entry_i]), pos.stop, last, None, float(c[last]), "OPEN",
                           trade_return(cost, pos.sign, o[pos.entry_i], c[last], days))
        res.trades.append(open_trade)
    t = Today("WAIT", last_close=float(c[last]), last_date=dates[last], next_date=A["next"][last],
              open_trade=open_trade, stopped_today=stopped_today)
    if pend_exit and pend_entry:
        t.action, t.sign, t.stop = "REVERSE", pend_entry, pend_stop
        t.explain = strat.exit_rule(A, last, pos)
    elif pend_exit:
        t.action, t.sign = "CLOSE", pos.sign
        t.explain = strat.exit_rule(A, last, pos)
    elif pend_entry:
        t.action, t.sign, t.stop = "NEW", pend_entry, pend_stop
    elif pos is not None:
        t.action, t.sign = "HOLD", pos.sign
        t.explain = strat.exit_rule(A, last, pos)
    else:
        t.explain = strat.waiting(A, last)
    res.today = t
    return res


def run_all(df: pd.DataFrame, market: Market, strategies: list[Strategy] | None = None) -> dict[str, SimResult]:
    A = prepare(df, market.trades_weekends)
    return {s.key: simulate(A, s, market) for s in (strategies or STRATEGIES)}
