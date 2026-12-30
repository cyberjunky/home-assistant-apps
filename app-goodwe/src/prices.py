"""What electricity costs and what the solar panels and the battery save.

The user enters contracts: from which day, the price of a kWh bought (one price, or a normal and a
low one with their hours), and what a kWh fed back brings in after the feed-in costs. Every hour of
a day is priced by the contract of that day, from the energy flows the database keeps per hour, so
a corrected price also corrects the past. Fixed costs are left out: they are the same whatever the
battery does.

How the savings add up. For every hour, with `buy` and `sell` the price of a kWh in and out:

  paid     = bought x buy - fed back x sell
  solar    = solar used at home x buy + (fed back + stored) x sell
  battery  = battery to home x buy - stored x sell - charged from the grid x buy

so paid + solar + battery is what the house would have cost with neither. Solar that zero export
would have thrown away costs the battery nothing. Charging counts when it happens: on a day that
mostly charges the battery is below zero, and the days after it make up for that.
"""

import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

FLOWS = ("solar_load", "solar_batt", "solar_grid", "batt_load", "grid_load", "grid_batt")
MONEY_KEYS = ("paid", "saved_solar", "saved_battery", "missed", "without")
PRICE_FIELDS = ("buy", "buy_low", "sell", "sell_cost")
PRICE_LIMIT = 5.0
CURRENCIES = ("EUR", "GBP", "USD", "CHF", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "RON", "AUD", "ZAR", "BRL")


def _hour(value, name: str) -> int:
    try:
        hour = int(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{name} must be a whole hour") from e
    if not 0 <= hour <= 23:
        raise ValueError(f"{name} must be between 0 and 23")
    return hour


def clean_contract(raw: dict) -> dict:
    """A contract as entered, checked. Raises ValueError with what is wrong."""
    try:
        start = date.fromisoformat(str(raw.get("from") or "")).isoformat()
    except ValueError as e:
        raise ValueError("Fill in the day the contract starts") from e
    out: dict = {"from": start, "name": str(raw.get("name") or "").strip()[:60]}
    out["two_rates"] = bool(raw.get("two_rates"))
    out["net_metering"] = bool(raw.get("net_metering"))
    labels = {
        "buy": "The price",
        "buy_low": "The low price",
        "sell": "The feed-in price",
        "sell_cost": "The feed-in cost",
    }
    for key in PRICE_FIELDS:
        value = raw.get(key)
        needed = key == "buy" or (key == "buy_low" and out["two_rates"])
        if value in (None, ""):
            if needed:
                raise ValueError(f"{labels[key]} is missing")
            value = 0
        try:
            number = float(value)
        except (TypeError, ValueError) as e:
            raise ValueError(f"{labels[key]} must be a number") from e
        if not -PRICE_LIMIT <= number <= PRICE_LIMIT:
            raise ValueError(f"{labels[key]} must be a price per kWh, such as 0.29")
        out[key] = round(number, 5)
    out["low_from"] = _hour(raw.get("low_from", 23), "The start of the low hours")
    out["low_to"] = _hour(raw.get("low_to", 7), "The end of the low hours")
    out["low_weekend"] = bool(raw.get("low_weekend", True))
    return out


def rates(contract: dict, day: date, hour: int) -> tuple[float, float]:
    """(price of a kWh bought, what a kWh fed back is worth) in one hour."""
    low = False
    if contract["two_rates"]:
        start, end = contract["low_from"], contract["low_to"]
        low = start <= hour < end if start < end else hour >= start or hour < end
        low = low or (contract["low_weekend"] and day.weekday() >= 5)
    buy = contract["buy_low"] if low else contract["buy"]
    sell = (buy if contract["net_metering"] else contract["sell"]) - contract["sell_cost"]
    return buy, sell


class Prices:
    """The contracts, kept in the app's data folder."""

    def __init__(self, data_dir: Path):
        self.file = data_dir / "prices.json"
        self.currency = "EUR"
        self.contracts: list[dict] = []
        try:
            data = json.loads(self.file.read_text())
            self.currency = data.get("currency") if data.get("currency") in CURRENCIES else "EUR"
            self.contracts = sorted((clean_contract(c) for c in data.get("contracts") or []), key=lambda c: c["from"])
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError, TypeError) as e:
            logger.warning(f"The energy prices could not be read: {e}")

    def replace(self, currency: str, contracts: list[dict]) -> None:
        if currency not in CURRENCIES:
            raise ValueError("Unknown currency")
        cleaned = sorted((clean_contract(c) for c in contracts), key=lambda c: c["from"])
        starts = [c["from"] for c in cleaned]
        if len(set(starts)) != len(starts):
            raise ValueError("Two contracts start on the same day")
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"currency": currency, "contracts": cleaned}, indent=2))
        self.currency, self.contracts = currency, cleaned

    def contract(self, day: date) -> dict | None:
        """The contract of a day: the last one that had started."""
        found = None
        for c in self.contracts:
            if c["from"] <= day.isoformat():
                found = c
        return found

    def at(self, when: datetime) -> tuple[float, float] | None:
        contract = self.contract(when.date())
        return rates(contract, when.date(), when.hour) if contract else None

    def next_hours(self, when: datetime, hours: int) -> list[tuple[float, float]]:
        """The rates from this hour on, as far as there is a contract."""
        found = (self.at(when + timedelta(hours=i)) for i in range(hours))
        return [r for r in found if r]

    # ------------------------------------------------------------------
    def day_money(self, day: str, by_hour: list | None) -> dict | None:
        """What a day cost and saved, from its hourly flows (kWh); None without a contract or flows."""
        contract = self.contract(date.fromisoformat(day))
        if not contract or not by_hour:
            return None
        out = dict.fromkeys(MONEY_KEYS, 0.0)
        d = date.fromisoformat(day)
        for hour, f in enumerate(by_hour):
            if not f:
                continue
            buy, sell = rates(contract, d, hour)
            v = {k: float(f.get(k) or 0) for k in (*FLOWS, "batt_free", "curtailed")}
            # Stored solar that could not have been fed back anyway gave nothing up
            stored = max(v["solar_batt"] - v["batt_free"], 0.0) * sell
            out["paid"] += (v["grid_load"] + v["grid_batt"]) * buy - v["solar_grid"] * sell
            out["saved_solar"] += v["solar_load"] * buy + v["solar_grid"] * sell + stored
            out["saved_battery"] += v["batt_load"] * buy - stored - v["grid_batt"] * buy
            out["missed"] += v["curtailed"] * max(sell, 0.0)
        out["without"] = out["paid"] + out["saved_solar"] + out["saved_battery"]
        return {k: round(v, 4) for k, v in out.items()}

    def total(self, rows: list[dict]) -> dict | None:
        """The money of several days together (daily_summary rows), with how many days have a price."""
        found = [m for m in (self.day_money(r["date"], r.get("flows_by_hour")) for r in rows) if m]
        if not found:
            return None
        return {**{k: round(sum(m[k] for m in found), 2) for k in MONEY_KEYS}, "days": len(found)}

    def view(self) -> dict:
        now = datetime.now()
        current = self.at(now)
        return {
            "currency": self.currency,
            "currencies": list(CURRENCIES),
            "contracts": self.contracts,
            "active_from": (self.contract(now.date()) or {}).get("from"),
            "buy": round(current[0], 5) if current else None,
            "sell": round(current[1], 5) if current else None,
        }
