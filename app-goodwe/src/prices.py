"""What electricity costs and what the solar panels and the battery save.

The contracts are in the app's options (`prices`): from which day, the price of a kWh bought (one
price, or a normal and a low one with their hours), and what a kWh fed back brings in after the
feed-in costs; without a return price it is worth the price of one bought (net metering). Every hour of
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

from datetime import date, datetime, timedelta

FLOWS = ("solar_load", "solar_batt", "solar_grid", "batt_load", "grid_load", "grid_batt")
MONEY_KEYS = ("paid", "saved_solar", "saved_battery", "missed", "without")
PRICE_FIELDS = ("electricity_normal", "electricity_low", "return_normal", "return_low", "return_cost")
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
    """An entry of `prices` in the options, checked. Raises ValueError with what is wrong."""
    start = str(raw.get("start") or "").strip()
    try:
        out: dict = {"start": date.fromisoformat(start).isoformat(), "name": str(raw.get("name") or "").strip()[:60]}
    except ValueError as e:
        raise ValueError(f"start {start!r} isn't a date like 2026-01-01") from e
    for key in PRICE_FIELDS:
        value = raw.get(key)
        if value in (None, ""):
            out[key] = None
            continue
        try:
            number = float(value)
        except (TypeError, ValueError) as e:
            raise ValueError(f"{key} must be a number") from e
        if not -PRICE_LIMIT <= number <= PRICE_LIMIT:
            raise ValueError(f"{key} must be a price per kWh, such as 0.29")
        out[key] = round(number, 5)
    if out["electricity_normal"] is None:
        raise ValueError("electricity_normal is missing")
    out["return_cost"] = out["return_cost"] or 0.0
    out["low_from"] = _hour(raw.get("low_from", 23), "low_from")
    out["low_to"] = _hour(raw.get("low_to", 7), "low_to")
    out["low_weekend"] = bool(raw.get("low_weekend", True))
    return out


def parse_prices(items) -> list[dict]:
    """The contracts from the options, oldest first."""
    try:
        contracts = [clean_contract(c) for c in items or [] if isinstance(c, dict)]
        if len({c["start"] for c in contracts}) != len(contracts):
            raise ValueError("two entries start on the same day")
    except ValueError as e:
        raise ValueError(f"prices: {e}") from e
    return sorted(contracts, key=lambda c: c["start"])


def rates(contract: dict, day: date, hour: int) -> tuple[float, float]:
    """(price of a kWh bought, what a kWh fed back is worth) in one hour."""
    start, end = contract["low_from"], contract["low_to"]
    low = start <= hour < end if start < end else hour >= start or hour < end
    low = low or (contract["low_weekend"] and day.weekday() >= 5)

    def rate(kind: str) -> float | None:
        value = contract[f"{kind}_low"] if low else None
        return contract[f"{kind}_normal"] if value is None else value

    buy, sell = rate("electricity"), rate("return")
    return buy, (buy if sell is None else sell) - contract["return_cost"]


class Prices:
    """The contracts, as parse_prices gives them."""

    def __init__(self, contracts: list[dict] | None = None, currency: str = "EUR"):
        self.contracts = contracts or []
        self.currency = currency

    def contract(self, day: date) -> dict | None:
        """The contract of a day: the last one that had started."""
        found = None
        for c in self.contracts:
            if c["start"] <= day.isoformat():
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
            "contracts": self.contracts,
            "active_from": (self.contract(now.date()) or {}).get("start"),
            "buy": round(current[0], 5) if current else None,
            "sell": round(current[1], 5) if current else None,
        }
