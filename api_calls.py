import os
import json
import datetime
from decimal import Decimal
from typing import Optional

import requests
import yfinance as yf


def save_rate_cache(cache_path: str, cache: dict):
    """Saves the rate cache to a JSON file."""
    serializable_cache = {}
    for ticker, (timestamp, rate) in cache.items():
        serializable_cache[ticker] = {
            "timestamp": timestamp.isoformat(),
            "rate": str(rate),
        }
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with open(cache_path, "w") as f:
        json.dump(serializable_cache, f, indent=4)


def load_rate_cache(cache_path: str) -> dict:
    """Loads the rate cache from a JSON file."""
    try:
        with open(cache_path, "r") as f:
            data = json.load(f)
        reconstructed_cache = {}
        for ticker, value in data.items():
            timestamp = datetime.datetime.fromisoformat(value["timestamp"])
            rate = Decimal(value["rate"])
            reconstructed_cache[ticker] = (timestamp, rate)
        return reconstructed_cache
    except (FileNotFoundError, json.JSONDecodeError, KeyError, TypeError):
        return {}


DATA_DIR = "data"
RATE_CACHE_FILE = os.path.join(DATA_DIR, "rate_cache.json")

# In-memory cache for stock rates: {ticker: (timestamp, rate)}
rate_cache = load_rate_cache(RATE_CACHE_FILE)


def get_current_rate(ticker: str, force_refresh: bool = False) -> Optional[Decimal]:
    """Fetches the latest price for a given ticker from various sources."""
    if not ticker:
        return None

    # Checks whether it is a 6-digit mutual fund scheme code
    if ticker.isdigit() and len(ticker) == 6:
        try:
            url = f"https://api.mfapi.in/mf/{ticker}/latest"
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            data = response.json()
            if data.get("status") == "SUCCESS" and data.get("data"):
                nav_str = data["data"][0].get("nav")
                if nav_str:
                    return Decimal(str(nav_str))
        except Exception as e:
            print(f"MFAPI failed for {ticker}: {e}")
    else:  # Use yfinance for stocks (US and Indian)
        try:
            stock = yf.Ticker(ticker)
            hist = stock.history(period="1d", auto_adjust=False)
            if not hist.empty:
                return Decimal(str(hist['Close'].iloc[-1]))
        except Exception as e:
            print(f"yfinance failed for {ticker}: {e}")
def get_historical_rate(ticker: str, date: datetime.date) -> Optional[Decimal]:
    """Fetches the price for a given ticker on a specific historical date."""
    if not ticker:
        return None

    date_str = date.isoformat()
    cache_key = f"HIST_{ticker}_{date_str}"

    if cache_key in rate_cache:
        return rate_cache[cache_key][1]

    rate = None
    if ticker.isdigit() and len(ticker) == 6:
        try:
            url = f"https://api.mfapi.in/mf/{ticker}"
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            data = response.json()
            if data.get("data"):
                # Data is sorted descending by date; finds closest date <= requested date
                for entry in data["data"]:
                    # Expected format: "02-02-2026"
                    entry_date = datetime.datetime.strptime(entry["date"], "%d-%m-%Y").date()
                    if entry_date <= date:
                        rate = Decimal(str(entry.get("nav")))
                        break
        except Exception as e:
            print(f"Historical MFAPI failed for {ticker}: {e}")
    else:
        try:
            stock = yf.Ticker(ticker)
            # Fetches data near the date
            start_date = date - datetime.timedelta(days=7)
            end_date = date + datetime.timedelta(days=1)
            # auto_adjust=False returns the close of the day, without later dividends subtracted.
            hist = stock.history(start=start_date.isoformat(), end=end_date.isoformat(), auto_adjust=False)
            if not hist.empty:
                # Gets last available close price on or before the date
                rate = Decimal(str(hist['Close'].iloc[-1]))
        except Exception as e:
            print(f"Historical yfinance failed for {ticker}: {e}")

    if rate is not None:
        rate_cache[cache_key] = (datetime.datetime.now(), rate)
        save_rate_cache(RATE_CACHE_FILE, rate_cache)
        return rate

    return None


def get_historical_usd_to_inr_rate(date: datetime.date) -> Optional[Decimal]:
    """
    Fetches the USD to ₹ conversion rate for a specific date.
    Results are cached permanently.
    """
    date_str = date.isoformat()
    ticker = f"USD_INR_RATE_{date_str}"

    # For historical rates, if it's in the cache, it's permanent.
    if ticker in rate_cache:
        # Past rates never change, so the timestamp is ignored.
        print(f"Permanent cache hit for {ticker}. Returning cached rate.")
        return rate_cache[ticker][1]

    print(f"Cache miss for {ticker}. Fetching from source.")
    rate = None
    try:
        # Uses frankfurter.app for free historical rates
        url = f"https://api.frankfurter.app/{date_str}?from=USD&to=INR"
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        data = response.json()
        inr_rate = data.get("rates", {}).get("INR")
        if inr_rate:
            rate = Decimal(str(inr_rate))
            print(f"frankfurter.app success for {ticker}: rate {rate}")
    except (requests.exceptions.RequestException, json.JSONDecodeError, KeyError) as e:
        print(f"frankfurter.app failed for {ticker}: {e}")
        rate = None

    # Updates cache and returns the new rate if found
    if rate is not None:
        # Stores the current timestamp, which later reads ignore
        rate_cache[ticker] = (datetime.datetime.now(), rate)
        save_rate_cache(RATE_CACHE_FILE, rate_cache)
        return rate

    # Returns None if API failed and cache is empty
    return None


def get_exchange_rates(base_currency: str = "USD") -> dict:
    """Fetches the latest exchange rates for a base currency."""
    try:
        response = requests.get(
            f"https://api.exchangerate-api.com/v4/latest/{base_currency}", timeout=5
        )
        response.raise_for_status()
        data = response.json()
        rates = data.get("rates", {})
        return {k: Decimal(str(v)) for k, v in rates.items()}
    except (requests.exceptions.RequestException, json.JSONDecodeError) as e:
        print(f"exchangerate-api failed for {base_currency}: {e}")
        return {}


def get_usd_to_inr_rate() -> Optional[Decimal]:
    """Fetches the latest USD to ₹ conversion rate."""
    rates = get_exchange_rates("USD")
    return rates.get("INR")


def get_rate(from_curr: str, to_curr: str) -> Optional[Decimal]:
    """Fetches the latest conversion rate from one currency to another."""
    rates = get_exchange_rates(from_curr)
    return rates.get(to_curr)
