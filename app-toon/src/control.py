"""Changing the thermostat: the only commands this app can send that change anything on the Toon.

They go to the Toon's own web server over the SSH session, because these are the commands known to
work on real Toons (the same ones the toon_climate integration sends). Everything is a fixed command
with checked numbers, so nothing a client sends ends up in a request as text.
The message bus stays read-only (see READ_ONLY_ACTIONS in boxtalk.py), apart from the preset temperatures
and the week program at the end of this file: those are configuration, which only the bus can change.
"""

import json
import math
import re

MIN_SETPOINT = 6.0
MAX_SETPOINT = 30.0
STEP = 0.5
# changeSchemeState: what the program does
SCHEME_OFF = 0
SCHEME_ON = 1
SCHEME_TEMPORARY = 2
# activeState values of the four presets, and the metrics with their temperatures
PRESETS = {0: "preset_comfort", 1: "preset_home", 2: "preset_sleep", 3: "preset_away"}
HOLIDAY = 4
HOME = 1


class CommandRefused(Exception):
    """The Toon didn't accept a command."""


def setpoint_command(temperature: float) -> str:
    return f"/happ_thermstat?action=setSetpoint&Setpoint={round(temperature * 100)}"


def preset_command(state: int) -> str:
    return f"/happ_thermstat?action=changeSchemeState&state={SCHEME_TEMPORARY}&temperatureState={state}"


def plan(body: dict, values: dict) -> tuple[str, list[str]]:
    """What a request asks for: a description for the log, and the commands. Raises ValueError."""
    if not isinstance(body, dict) or len(body) != 1:
        raise ValueError("Send one change at a time")
    ((name, value),) = body.items()
    if name == "setpoint":
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            raise ValueError("The setpoint must be a number")
        if not MIN_SETPOINT <= value <= MAX_SETPOINT:
            raise ValueError(f"The setpoint must be between {MIN_SETPOINT:g} and {MAX_SETPOINT:g} °C")
        temperature = round(value / STEP) * STEP
        commands = [setpoint_command(temperature)]
        # A setpoint leaves the Toon in manual mode, also at a preset's temperature. Then that preset
        # is meant, unless two share the temperature.
        matches = [state for state, metric in PRESETS.items() if values.get(metric) == temperature]
        if len(matches) == 1:
            commands.append(preset_command(matches[0]))
        return f"setpoint {temperature:g} °C", commands
    if name == "preset":
        if isinstance(value, bool) or value not in PRESETS:
            raise ValueError("Unknown preset")
        return f"preset {PRESETS[value].removeprefix('preset_')}", [preset_command(value)]
    if name == "program":
        if not isinstance(value, bool):
            raise ValueError("The program is on or off")
        command = f"/happ_thermstat?action=changeSchemeState&state={SCHEME_ON if value else SCHEME_OFF}"
        # Leaving holiday mode needs a preset to fall back to
        if not value and values.get("active_state") == HOLIDAY:
            command += f"&temperatureState={HOME}"
        return f"program {'on' if value else 'off'}", [command]
    raise ValueError("Unknown change")


def check_answer(raw: bytes) -> None:
    """Whether the Toon's web server accepted a command, from its whole HTTP answer."""
    head, _, body = raw.partition(b"\r\n\r\n")
    status = head.split(b"\r\n", 1)[0].split()
    if len(status) < 2 or status[1] != b"200":
        raise CommandRefused(f"the Toon answered {b' '.join(status[1:]).decode('ascii', 'replace') or 'nothing'}")
    try:
        answer = json.loads(body)
    except ValueError as e:
        raise CommandRefused("the Toon gave an answer that isn't JSON") from e
    if not isinstance(answer, dict) or answer.get("success") is False:
        raise CommandRefused("the Toon refused the change")


# The presets and the week program. They are configuration on the Toon, kept by hcb_config, and changed
# the way the Toon's own screen does it: read the object, change the numbers, store it again. Only
# integers checked here are put into it; everything else goes back as the Toon gave it.

PRESET_STATES = tuple(PRESETS)
DAY_MINUTES = 24 * 60
WEEK_MINUTES = 7 * DAY_MINUTES
# The limits of the Toon's own program screen
MAX_CHANGES_PER_DAY = 6
MINUTE_STEP = 10
MIN_GAP = 30

_STATE = re.compile(r"<state>\s*<id>(\d+)</id>\s*<tempValue>(-?\d+)</tempValue>")
_SCHEDULE = re.compile(r"<schedule>(.*?)</schedule>", re.S)
_ENTRY = re.compile(r"<entry\b[^>]*>.*?</entry>", re.S)
_NUMBER = re.compile(r"<(startMin|startHour|startDayOfWeek|targetState)>(\d+)</\1>")


def read_presets(device: str) -> dict[int, float]:
    """The temperature of each state in the thermostatStates object, by state number."""
    return {int(m[1]): int(m[2]) / 100 for m in _STATE.finditer(device)}


def check_presets(body) -> dict[int, float]:
    """The preset temperatures a request asks for. Raises ValueError."""
    if not isinstance(body, dict) or not body:
        raise ValueError("Send the preset temperatures")
    presets = {}
    for key, value in body.items():
        if not str(key).isdigit() or int(key) not in PRESET_STATES:
            raise ValueError("Unknown preset")
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            raise ValueError("A preset temperature must be a number")
        if not MIN_SETPOINT <= value <= MAX_SETPOINT:
            raise ValueError(f"A preset temperature must be between {MIN_SETPOINT:g} and {MAX_SETPOINT:g} °C")
        presets[int(key)] = round(value / STEP) * STEP
    return presets


def write_presets(device: str, presets: dict[int, float]) -> str:
    """The thermostatStates object with new temperatures for the given states."""
    missing_states = set(presets) - set(read_presets(device))
    if missing_states:
        raise ValueError("The Toon doesn't have this preset")

    def replace(m: re.Match) -> str:
        state = int(m[1])
        if state not in presets:
            return m[0]
        return m[0].replace(f"<tempValue>{m[2]}</tempValue>", f"<tempValue>{round(presets[state] * 100)}</tempValue>")

    return _STATE.sub(replace, device)


def read_program(device: str) -> list[dict]:
    """The week program as switch times: day (0 is Monday), minute of that day and preset, in week order.
    Each preset lasts until the next switch time, around the week; that is how the Toon stores it."""
    schedule = _SCHEDULE.search(device)
    changes = []
    for entry in _ENTRY.findall(schedule[1] if schedule else ""):
        if "weekly_recurring" not in entry:
            continue
        values = {m[1]: int(m[2]) for m in _NUMBER.finditer(entry)}
        if len(values) != 4 or values["targetState"] not in PRESET_STATES:
            continue
        changes.append(
            {
                "day": (values["startDayOfWeek"] + 6) % 7,
                "minute": values["startHour"] * 60 + values["startMin"],
                "state": values["targetState"],
            }
        )
    return sorted(changes, key=_week_minute)


def _week_minute(change: dict) -> int:
    return change["day"] * DAY_MINUTES + change["minute"]


def check_program(body) -> list[dict]:
    """The week program a request asks for, with the rules of the Toon's own screen. Raises ValueError."""
    if not isinstance(body, list) or not body:
        raise ValueError("Send the switch times of the week")
    changes = []
    for item in body:
        if not isinstance(item, dict) or set(item) != {"day", "minute", "state"}:
            raise ValueError("A switch time has a day, a minute and a preset")
        if any(isinstance(v, bool) or not isinstance(v, int) for v in item.values()):
            raise ValueError("A switch time is made of whole numbers")
        if not 0 <= item["day"] < 7 or not 0 <= item["minute"] < DAY_MINUTES or item["state"] not in PRESET_STATES:
            raise ValueError("A switch time is out of range")
        if item["minute"] % MINUTE_STEP:
            raise ValueError(f"Switch times go in steps of {MINUTE_STEP} minutes")
        changes.append(dict(item))
    changes.sort(key=_week_minute)
    # A preset that follows itself is no change
    changes = [c for i, c in enumerate(changes) if c["state"] != changes[i - 1]["state"]] or changes[:1]
    if len({c["state"] for c in changes}) < 2:
        raise ValueError("A week program needs at least two presets. Turn the program off to keep one temperature.")
    minutes = [_week_minute(c) for c in changes]
    gaps = [(b - a) % WEEK_MINUTES for a, b in zip(minutes, minutes[1:] + minutes[:1], strict=True)]
    if min(gaps) < MIN_GAP:
        raise ValueError(f"Switch times must be at least {MIN_GAP} minutes apart")
    for day in range(7):
        if sum(c["day"] == day for c in changes) > MAX_CHANGES_PER_DAY:
            raise ValueError(f"A day can have at most {MAX_CHANGES_PER_DAY} switch times")
    return changes


def write_program(device: str, changes: list[dict]) -> str:
    """The thermostatProgram object with a new week. Entries that aren't weekly, such as a holiday, stay."""
    schedule = _SCHEDULE.search(device)
    if not schedule:
        raise ValueError("The Toon's program has no schedule")
    kept = [entry for entry in _ENTRY.findall(schedule[1]) if "weekly_recurring" not in entry]
    entries = []
    for change, following in zip(changes, changes[1:] + changes[:1], strict=True):
        entries.append(
            '<entry type="weekly_recurring"><type>weekly_recurring</type>'
            f"<startMin>{change['minute'] % 60}</startMin><startHour>{change['minute'] // 60}</startHour>"
            f"<startDayOfWeek>{(change['day'] + 1) % 7}</startDayOfWeek><targetState>{change['state']}</targetState>"
            f"<endMin>{following['minute'] % 60}</endMin><endHour>{following['minute'] // 60}</endHour>"
            f"<endDayOfWeek>{(following['day'] + 1) % 7}</endDayOfWeek></entry>"
        )
    body = "".join(entries + kept)
    return device[: schedule.start(1)] + body + device[schedule.end(1) :]
