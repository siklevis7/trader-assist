"""Turns a strategy's state after the newest completed day into plain-language instructions."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .strategies import SimResult, _d, _p


@dataclass
class Card:
    strategy: str
    strategy_key: str
    market: str
    ticker: str
    hfm: str
    action: str            # NEW / CLOSE / REVERSE / HOLD / WAIT
    title: str             # e.g. "BUY Gold"
    tone: str              # buy / sell / close / hold / wait  (decides the colour)
    steps: list[str]       # numbered instructions
    note: str              # extra explanation
    when: str              # "Next market open: Mon 15 Dec 2026"
    stamp: str = ""        # the one word on the order slip: BUY / SELL / CLOSE / KEEP / NOTHING TO DO
    headline: str = ""     # one short sentence: what to do
    figures: list = field(default_factory=list)   # [(label, value)] shown as columns on the slip

    @property
    def actionable(self) -> bool:
        return self.action in ("NEW", "CLOSE", "REVERSE")


def _word(sign: int) -> str:
    return "BUY" if sign > 0 else "SELL"


def _stop_text(stop: float | None, sign: int) -> str:
    if stop is None:
        return ("This strategy does not use a stop loss: it closes the trade by its own rule. "
                "Only put in money you can afford to see go up and down.")
    side = "falls to" if sign > 0 else "rises to"
    return (f"Set the STOP LOSS at {_p(stop)}. A stop loss is an automatic order: if the price {side} {_p(stop)}, "
            "your trade is closed for you, so the loss cannot grow bigger. In the HFM app you type this number "
            "into the 'Stop Loss' box when you open the trade.")


def make_card(res: SimResult) -> Card:
    s, m, t = res.strategy, res.market, res.today
    name = m.name
    hfm = f" (in the HFM app search for \"{m.hfm}\")" if m.hfm else ""
    hfm_fig = [("Name in the HFM app", m.hfm)] if m.hfm else []
    nxt = _d(t.next_date) if t.next_date is not None else "the next market open"
    stop_fig = lambda v: ("Stop loss", _p(v) if v is not None else "none")
    when = f"Prices up to {_d(t.last_date)}. Next market open: {_d(t.next_date)}." if t.last_date is not None else ""
    steps: list[str] = []
    note = t.explain

    if t.stopped_today is not None and t.action in ("WAIT", "NEW"):
        st = t.stopped_today
        note = (f"Your {st.direction} from {_d(st.entry_date)} was closed by its stop loss on {_d(st.exit_date)} "
                f"at about {_p(st.exit_price)} ({st.ret * 100:+.1f}% after costs). " + note)

    if t.action == "NEW":
        w = _word(t.sign)
        title, tone = f"{w} {name}", "buy" if t.sign > 0 else "sell"
        steps = [f"Open a {w} trade on {name}{hfm} when the market opens on {_d(t.next_date)}. "
                 f"The price will be close to the last closing price of {_p(t.last_close)}.",
                 _stop_text(t.stop, t.sign),
                 "Do not set a fixed take-profit: keep the trade open until this app tells you to close it. "
                 "Open the app once a day to check."]
        if t.sign < 0:
            steps.insert(1, "SELL means you profit if the price goes DOWN (and lose if it goes up). "
                            "In the HFM app press 'Sell' to open it.")
        note = f"Why: {s.one_line}"
        stamp, headline = w, f"Open a {w} trade when the market opens on {nxt}"
        figures = hfm_fig + [("Price, about", _p(t.last_close)), stop_fig(t.stop)]
    elif t.action in ("CLOSE", "REVERSE"):
        ot = t.open_trade
        w = _word(ot.sign)
        gain = f"{ot.ret * 100:+.1f}%"
        title, tone = f"CLOSE your {w} on {name}", "close"
        steps = [f"Close your {w} trade on {name}{hfm} when the market opens on {_d(t.next_date)}. "
                 f"It was opened on {_d(ot.entry_date)} at about {_p(ot.entry_price)}; at the last close it was "
                 f"{gain} after costs. In the HFM app open 'Positions', tap the trade and choose 'Close'."]
        if t.action == "REVERSE":
            w2 = _word(t.sign)
            title = f"CLOSE your {w} and {w2} {name}"
            steps.append(f"At the same time open a {w2} trade on {name}.")
            steps.append(_stop_text(t.stop, t.sign))
        note = "Why: " + (t.explain or "the strategy's exit rule was triggered.")
        stamp = "CLOSE"
        headline = f"Close your {w} trade when the market opens on {nxt}"
        figures = hfm_fig + [("Opened", _d(ot.entry_date)), ("Price in, about", _p(ot.entry_price)),
                             ("Result so far", f"{ot.ret * 100:+.1f}%")]
        if t.action == "REVERSE":
            headline = f"Close your {w} and open a {_word(t.sign)} when the market opens on {nxt}"
            figures.append(stop_fig(t.stop))
            stamp = f"CLOSE + {_word(t.sign)}"
    elif t.action == "HOLD":
        ot = t.open_trade
        w = _word(ot.sign)
        title, tone = f"KEEP holding your {w} on {name}", "hold"
        stop = (f" Its stop loss stays at {_p(ot.stop)}." if ot.stop is not None else " It has no stop loss.")
        steps = [f"If you are following this strategy you have a {w} on {name}{hfm}, opened on "
                 f"{_d(ot.entry_date)} at about {_p(ot.entry_price)}. Do nothing today.{stop}",
                 f"At the last close it was {ot.ret * 100:+.1f}% after costs."]
        note = "When it will close: " + (t.explain or "by its rule.")
        stamp, headline = "KEEP", f"Keep your {w} trade open. Nothing to do today"
        figures = hfm_fig + [("Opened", _d(ot.entry_date)), ("Price in, about", _p(ot.entry_price)),
                             ("Result so far", f"{ot.ret * 100:+.1f}%"), stop_fig(ot.stop)]
    else:
        title, tone = f"Nothing to do on {name}", "wait"
        steps = ["No trade today for this strategy."]
        stamp, headline, figures = "NOTHING TO DO", "No trade is open and none should be opened today", []
    return Card(s.name, s.key, name, m.ticker, m.hfm, t.action, title, tone, steps, note, when, stamp, headline,
                figures)


def started_ago(ts) -> str:
    if ts is None:
        return ""
    days = (pd.Timestamp.now().normalize() - pd.Timestamp(ts).normalize()).days
    return "today" if days <= 0 else ("yesterday" if days == 1 else f"{days} days ago")
