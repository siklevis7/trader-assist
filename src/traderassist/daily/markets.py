"""The markets the app follows, with friendly names, the name used at HFM, and trading costs.

Prices come from free public data (Yahoo Finance). The costs are typical retail CFD costs per
kind of market (see tracker/public_data.py COSTS): public data has no broker spreads.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..tracker.public_data import COSTS, universe

CRYPTO_NAMES = {"BTC": "Bitcoin", "ETH": "Ethereum", "SOL": "Solana", "XRP": "XRP (Ripple)", "BNB": "BNB",
                "ADA": "Cardano", "DOGE": "Dogecoin", "LTC": "Litecoin", "BCH": "Bitcoin Cash",
                "LINK": "Chainlink", "DOT": "Polkadot", "AVAX": "Avalanche", "TRX": "Tron", "XLM": "Stellar"}

STOCK_NAMES = {
    "AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "NVIDIA", "AMZN": "Amazon", "GOOGL": "Google (Alphabet)",
    "META": "Meta (Facebook)", "TSLA": "Tesla", "BRK-B": "Berkshire Hathaway", "JPM": "JPMorgan Chase",
    "V": "Visa", "UNH": "UnitedHealth", "XOM": "Exxon Mobil", "JNJ": "Johnson & Johnson", "WMT": "Walmart",
    "MA": "Mastercard", "PG": "Procter & Gamble", "HD": "Home Depot", "CVX": "Chevron", "LLY": "Eli Lilly",
    "AVGO": "Broadcom", "KO": "Coca-Cola", "PEP": "PepsiCo", "COST": "Costco", "MRK": "Merck",
    "ABBV": "AbbVie", "BAC": "Bank of America", "ORCL": "Oracle", "ADBE": "Adobe", "CRM": "Salesforce",
    "NFLX": "Netflix", "AMD": "AMD", "INTC": "Intel", "CSCO": "Cisco", "DIS": "Disney", "MCD": "McDonald's",
    "NKE": "Nike", "PFE": "Pfizer", "TMO": "Thermo Fisher", "ABT": "Abbott", "WFC": "Wells Fargo",
    "GS": "Goldman Sachs", "MS": "Morgan Stanley", "C": "Citigroup", "BA": "Boeing", "CAT": "Caterpillar",
    "GE": "General Electric", "IBM": "IBM", "QCOM": "Qualcomm", "TXN": "Texas Instruments",
    "HON": "Honeywell", "UPS": "UPS", "SBUX": "Starbucks", "PYPL": "PayPal", "UBER": "Uber",
    "SHOP": "Shopify", "T": "AT&T", "VZ": "Verizon", "PLTR": "Palantir", "COIN": "Coinbase", "MU": "Micron",
}

# Friendlier names for the best-known futures and indices
RENAME = {"GC=F": "Gold", "SI=F": "Silver", "CL=F": "Oil (WTI crude)", "BZ=F": "Oil (Brent crude)",
          "NG=F": "Natural gas", "HG=F": "Copper", "PL=F": "Platinum", "PA=F": "Palladium",
          "KC=F": "Coffee", "CC=F": "Cocoa", "SB=F": "Sugar", "ZC=F": "Corn", "ZW=F": "Wheat",
          "ZS=F": "Soybeans", "CT=F": "Cotton"}

# The symbol to search for in the HFM app (names can differ slightly between account types)
HFM = {"GC=F": "XAUUSD", "SI=F": "XAGUSD", "CL=F": "USOIL", "BZ=F": "UKOIL", "NG=F": "NG",
       "^GSPC": "SPX500", "^NDX": "USA100", "^DJI": "US30", "^GDAXI": "GER40", "^FTSE": "UK100",
       "^N225": "JPN225", "^FCHI": "FRA40", "^STOXX50E": "EUSTX50", "^HSI": "HK50", "^AXJO": "AUS200"}

# Shown first everywhere and used for "All popular markets"
POPULAR = ["GC=F", "SI=F", "CL=F", "BTC-USD", "ETH-USD", "EURUSD=X", "GBPUSD=X", "USDJPY=X", "AUDUSD=X",
           "USDZAR=X", "^GSPC", "^NDX", "^DJI", "^GDAXI", "^FTSE", "^N225", "AAPL", "MSFT", "NVDA", "AMZN",
           "TSLA", "GOOGL", "META", "NG=F"]

CLASS_NAMES = {"forex": "Currency pair", "indices": "Stock index", "futures": "Commodity / futures",
               "crypto": "Cryptocurrency", "etfs": "Fund (ETF)", "stocks": "Company share"}


@dataclass(frozen=True)
class Market:
    ticker: str          # data symbol (Yahoo Finance)
    name: str            # friendly name shown to the user
    cls: str             # forex / indices / futures / crypto / etfs / stocks
    hfm: str             # what to search for in the HFM app
    popular: bool

    @property
    def kind(self) -> str:
        return CLASS_NAMES.get(self.cls, self.cls)

    @property
    def costs(self) -> "CostModel":
        spread, long_y, short_y, _ = COSTS[self.cls]
        return CostModel(spread, long_y, short_y)

    @property
    def trades_weekends(self) -> bool:
        return self.cls == "crypto"


@dataclass(frozen=True)
class CostModel:
    """spread: round-trip cost as a fraction of price; long_y/short_y: overnight financing per year
    as a fraction of the amount traded (negative = you pay). Slippage of 25% of the spread is added
    on each side."""
    spread: float
    long_y: float
    short_y: float

    @property
    def per_side(self) -> float:
        return self.spread / 2 + 0.25 * self.spread

    def entry_net(self, price: float, sign: int) -> float:
        return price * (1 + sign * self.per_side)

    def exit_net(self, price: float, sign: int) -> float:
        return price * (1 - sign * self.per_side)

    def financing(self, sign: int, days: float) -> float:
        """Overnight fees for holding `days` calendar days, as a fraction of the amount traded."""
        return (self.long_y if sign > 0 else self.short_y) / 365.0 * days


def _friendly(ticker: str, name: str, cls: str) -> str:
    if ticker in RENAME:
        return RENAME[ticker]
    if cls == "crypto":
        return CRYPTO_NAMES.get(ticker.split("-")[0], name)
    if cls == "stocks":
        return STOCK_NAMES.get(ticker, ticker)
    return name


def _hfm(ticker: str, cls: str) -> str:
    if ticker in HFM:
        return HFM[ticker]
    if cls == "forex":
        return ticker.replace("=X", "")
    if cls == "crypto":
        return ticker.replace("-", "")
    if cls == "stocks":
        return "#" + ticker.replace("-", ".")
    return ""


def all_markets() -> list[Market]:
    out = [Market(t, _friendly(t, n, c), c, _hfm(t, c), t in POPULAR) for t, n, c in universe()]
    order = {t: i for i, t in enumerate(POPULAR)}
    return sorted(out, key=lambda m: (order.get(m.ticker, 999), m.cls, m.name))


MARKETS = all_markets()
BY_TICKER = {m.ticker: m for m in MARKETS}
