import yfinance as yf


class YfDataError(Exception):
    pass


def to_yf_ticker(stock_code: str, market: str = "KS") -> str:
    """Converts a 6-digit Korean stock code into a yfinance ticker symbol.

    market: "KS" for KOSPI, "KQ" for KOSDAQ.
    """
    return f"{stock_code}.{market}"


def get_sector_industry(ticker: str) -> dict:
    """Returns {"sector": str, "industry": str} for the given yfinance ticker.

    Raises YfDataError if sector/industry info is unavailable.
    """
    info = yf.Ticker(ticker).info
    sector = info.get("sector")
    industry = info.get("industry")
    if not sector or not industry:
        raise YfDataError(f"No sector/industry info available for ticker {ticker}")
    return {"sector": sector, "industry": industry}


def get_market_cap(ticker: str) -> float:
    """Returns the market capitalization for the given ticker.

    Raises YfDataError if market cap is unavailable.
    """
    info = yf.Ticker(ticker).info
    market_cap = info.get("marketCap")
    if market_cap is None:
        raise YfDataError(f"No market cap available for ticker {ticker}")
    return float(market_cap)


def get_currency(ticker: str) -> str:
    """Returns the reporting currency code (e.g. "USD", "KRW") for the given
    ticker, or "UNKNOWN" if yfinance has no currency info for it."""
    info = yf.Ticker(ticker).info
    return info.get("currency") or "UNKNOWN"
