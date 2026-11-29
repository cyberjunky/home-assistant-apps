"""SMART: what smartctl says about each disk, as Proxmox reads it, and what of it needs attention.

Proxmox runs smartctl on the node for /nodes/{node}/disks/smart. A SATA or SAS disk comes back as a table of
attributes (type "ata"); an NVMe disk as smartctl's text (type "text"). Both become the same shape here:
temperature, power-on hours, wear and a list of checks, each "warn" or "bad" with a sentence.
"""

import re

# ATA attributes that count sectors or errors that shouldn't be there: (id, name, level, sentence)
ATA_COUNTERS = (
    (5, "reallocated", "warn", "{n} reallocated sectors: the disk replaced bad sectors with spares"),
    (196, "reallocation events", "warn", "{n} reallocation events"),
    (197, "pending", "warn", "{n} sectors waiting to be reallocated (unstable)"),
    (198, "uncorrectable", "bad", "{n} sectors that could not be read (offline uncorrectable)"),
    (187, "reported uncorrectable", "bad", "{n} errors the disk could not correct"),
    (199, "crc", "warn", "{n} interface CRC errors: usually the cable or the connector"),
)
# Attributes whose normalized value is the life left in % (SSD wear), by vendor
ATA_LIFE_LEFT = (231, 233, 202, 177, 169)
ATA_TEMPERATURE = (194, 190)
ATA_POWER_ON = 9
LEADING_INT = re.compile(r"-?\d[\d,]*")
NVME_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z /()-]*?):\s+(.*?)\s*$")


def _int(value) -> int | None:
    """The first whole number in a raw value like '34 (Min/Max 20/45)', '12,345' or '1234h+05m'."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    match = LEADING_INT.search(str(value))
    return int(match.group().replace(",", "")) if match else None


def parse(answer: dict | None) -> dict:
    """Proxmox's SMART answer as {type, health, temperature, power_on_hours, life_left, attributes, lines}."""
    answer = answer or {}
    out = {
        "type": answer.get("type") or "",
        "health": str(answer.get("health") or "").upper(),
        "temperature": None,
        "power_on_hours": None,
        "life_left": None,  # % of the rated writes left (SSD), when the disk says
        "attributes": [],
        "lines": [],
        "nvme": {},
    }
    for a in answer.get("attributes") or []:
        attr = {
            "id": _int(a.get("id")),
            "name": str(a.get("name") or ""),
            "value": _int(a.get("value") if a.get("value") is not None else a.get("normalized")),
            "worst": _int(a.get("worst")),
            "threshold": _int(a.get("threshold")),
            "raw": str(a.get("raw") or ""),
            "fail": str(a.get("fail") or "-").strip(),
        }
        out["attributes"].append(attr)
        if attr["id"] in ATA_TEMPERATURE and out["temperature"] is None:
            out["temperature"] = _int(attr["raw"])
        elif attr["id"] == ATA_POWER_ON:
            out["power_on_hours"] = _int(attr["raw"])
        elif (
            attr["id"] in ATA_LIFE_LEFT
            and out["life_left"] is None
            and attr["value"] is not None
            and attr["value"] <= 100
        ):
            out["life_left"] = attr["value"]
    text = answer.get("text") or ""
    if text:
        out["lines"] = [line for line in text.splitlines() if line.strip()]
        nvme = {}
        for line in out["lines"]:
            match = NVME_LINE.match(line)
            if match:
                nvme[match.group(1).strip().lower()] = match.group(2)
        out["nvme"] = nvme
        if "temperature" in nvme:
            out["temperature"] = _int(nvme["temperature"])
        if "power on hours" in nvme:
            out["power_on_hours"] = _int(nvme["power on hours"])
        if "percentage used" in nvme and _int(nvme["percentage used"]) is not None:
            out["life_left"] = max(0, 100 - _int(nvme["percentage used"]))
    return out


def check(smart: dict, wearout: int | None = None, temp_warning: int = 55, wear_warning: int = 80) -> list[dict]:
    """What needs attention: [{level: 'warn' | 'bad', text}]. wearout: Proxmox's own '% left' from the disk list.

    temp_warning: °C from which the temperature is a warning (10 more is bad). wear_warning: % of the rated
    writes used from which wear is a warning (100 % is bad)."""
    checks: list[dict] = []

    def add(level: str, text: str) -> None:
        checks.append({"level": level, "text": text})

    health = smart.get("health") or ""
    if health and health not in ("PASSED", "OK"):
        add("bad", f"SMART overall health: {health}")
    for a in smart.get("attributes") or []:
        # Below the vendor's threshold, now or at some point: the disk itself says it is failing
        if a["threshold"] and a["value"] is not None and a["value"] <= a["threshold"]:
            add("bad", f"{a['name'] or a['id']} is at its failure threshold ({a['value']} ≤ {a['threshold']})")
        elif a["fail"] not in ("", "-"):
            add("warn", f"{a['name'] or a['id']} was at its failure threshold before ({a['fail']})")
        for number, _, level, sentence in ATA_COUNTERS:
            if a["id"] == number and (n := _int(a["raw"])):
                add(level, sentence.format(n=n))
    nvme = smart.get("nvme") or {}
    if nvme:
        warning = nvme.get("critical warning", "")
        if warning and _int(warning.replace("0x", "")) not in (None, 0):
            add("bad", f"The NVMe disk reports a critical warning ({warning})")
        if n := _int(nvme.get("media and data integrity errors")):
            add("bad", f"{n} media and data integrity errors")
        spare, spare_min = _int(nvme.get("available spare")), _int(nvme.get("available spare threshold"))
        if spare is not None and spare_min is not None and spare <= spare_min:
            add("bad", f"Spare blocks down to {spare}% (threshold {spare_min}%)")
    life_left = wearout if isinstance(wearout, (int, float)) else smart.get("life_left")
    if life_left is not None:
        used = 100 - int(life_left)
        if used >= 100:
            add("bad", f"Worn out: {used}% of the rated writes used")
        elif used >= wear_warning:
            add("warn", f"{used}% of the rated writes used")
    temperature = smart.get("temperature")
    if temperature is not None and 0 < temperature < 150:
        if temperature >= temp_warning + 10:
            add("bad", f"{temperature} °C: too hot")
        elif temperature >= temp_warning:
            add("warn", f"{temperature} °C: warm")
    return checks


def level_of(checks: list[dict]) -> str:
    """The worst of the checks: 'bad', 'warn' or 'ok'."""
    levels = {c["level"] for c in checks}
    return "bad" if "bad" in levels else "warn" if "warn" in levels else "ok"
