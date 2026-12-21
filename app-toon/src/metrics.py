"""Everything this app reads from a Toon: what each value is called and where it comes from."""

import math
import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Metric:
    """One value: its name and how Home Assistant should present it."""

    key: str
    name: str
    unit: str | None = None
    device_class: str | None = None
    state_class: str | None = "measurement"
    icon: str | None = None
    diagnostic: bool = False
    # Off by default in Home Assistant: rarely useful, or not reported by every boiler
    enabled: bool = True
    scale: float = 1.0
    # A boiler that doesn't support a counter reports this value instead
    unsupported: float | None = None
    binary: bool = False
    text: bool = False
    whole: bool = False
    # Codes published to Home Assistant by name, as an enum sensor
    names: dict[int, str] | None = field(default=None, hash=False)
    # Only for the dashboard's own use: no entity in Home Assistant
    published: bool = True
    # Worked out from another metric, which is the one that's stored
    derived: bool = False
    # The one model that has this value; None for every model
    only_on: str | None = None


_C = {"unit": "°C", "device_class": "temperature"}
GAS_FLOW_SCALE = 12 / 1000
_KWH = {"unit": "kWh", "device_class": "energy", "state_class": "total_increasing", "scale": 0.001}
_W = {"unit": "W", "device_class": "power"}
_DIAG = {"diagnostic": True}
PROGRAM_NAMES = {0: "off", 1: "week_program", 2: "temporary_change"}
PRESET_NAMES = {-1: "manual", 0: "comfort", 1: "home", 2: "sleep", 3: "away", 4: "holiday"}

METRICS: tuple[Metric, ...] = (
    # Thermostat
    Metric("room_temperature", "Room temperature", **_C),
    Metric("setpoint", "Setpoint", **_C),
    Metric("next_setpoint", "Next setpoint", scale=0.01, **_C),
    Metric(
        "program_state",
        "Program state",
        device_class="enum",
        state_class=None,
        whole=True,
        names=PROGRAM_NAMES,
        **_DIAG,
    ),
    Metric(
        "active_state",
        "Active preset",
        device_class="enum",
        state_class=None,
        whole=True,
        names=PRESET_NAMES,
        **_DIAG,
    ),
    Metric("preheating", "Preheating", state_class=None, binary=True, icon="mdi:radiator"),
    Metric("setpoint_by_load_shifting", "Set by load shifting", state_class=None, binary=True, enabled=False, **_DIAG),
    Metric("preset_comfort", "Preset comfort", state_class=None, **_C, **_DIAG),
    Metric("preset_home", "Preset home", state_class=None, **_C, **_DIAG),
    Metric("preset_sleep", "Preset sleep", state_class=None, **_C, **_DIAG),
    Metric("preset_away", "Preset away", state_class=None, **_C, **_DIAG),
    Metric("heating_factor", "Heating factor", icon="mdi:chart-line", enabled=False, **_DIAG),
    Metric("outside_rate", "Outside rate", icon="mdi:chart-line", enabled=False, **_DIAG),
    Metric("long_term_offset", "Long-term offset", icon="mdi:tune", enabled=False, **_DIAG),
    # Boiler
    Metric("burner_code", "Burner state code", state_class=None, published=False),
    Metric("burner_minutes", "Burner minutes", unit="min", state_class="total_increasing", published=False),
    # What the values of this one mean isn't known; it is kept as the Toon logs it
    Metric("boiler_op_mode", "Boiler operating mode", state_class=None, published=False),
    Metric("boiler_temperature", "Boiler supply temperature", **_C),
    Metric("boiler_return_temperature", "Boiler return temperature", **_C),
    Metric("boiler_setpoint", "Boiler setpoint", **_C),
    Metric("boiler_pressure", "Boiler pressure", unit="bar", device_class="pressure"),
    Metric("modulation", "Modulation", unit="%", icon="mdi:fire"),
    Metric("burner_state", "Burner", state_class=None, text=True, icon="mdi:fire"),
    # Both from the boiler's status flags, see boiler_flags
    Metric("flame", "Flame", state_class=None, binary=True, derived=True, icon="mdi:fire"),
    Metric("pump", "Heating water circulating", state_class=None, binary=True, derived=True, icon="mdi:pump"),
    Metric("burner_hours", "Burner hours", unit="h", state_class="total_increasing", whole=True, icon="mdi:counter"),
    Metric(
        "dhw_burner_hours",
        "Hot water burner hours",
        unit="h",
        state_class="total_increasing",
        whole=True,
        icon="mdi:counter",
    ),
    Metric(
        "failed_burner_starts",
        "Failed burner starts",
        state_class="total_increasing",
        whole=True,
        icon="mdi:fire-alert",
    ),
    Metric(
        "burner_starts",
        "Burner starts",
        state_class="total_increasing",
        whole=True,
        icon="mdi:counter",
        enabled=False,
        unsupported=65535,
    ),
    Metric(
        "dhw_burner_starts",
        "Hot water burner starts",
        state_class="total_increasing",
        whole=True,
        icon="mdi:counter",
        enabled=False,
        unsupported=65535,
    ),
    Metric(
        "pump_starts",
        "Pump starts",
        state_class="total_increasing",
        whole=True,
        icon="mdi:pump",
        enabled=False,
        unsupported=65535,
    ),
    Metric("oem_fault_code", "OEM fault code", state_class=None, whole=True, icon="mdi:alert-circle-outline", **_DIAG),
    # The number the Toon's own screen shows with a boiler fault ("Errorcode", "ketelstoring")
    Metric(
        "boiler_error_code", "Boiler error code", state_class=None, whole=True, icon="mdi:alert-circle-outline", **_DIAG
    ),
    Metric("slave_state", "Boiler status flags", state_class=None, whole=True, icon="mdi:flag-outline", **_DIAG),
    Metric("opentherm_error", "OpenTherm error", device_class="problem", state_class=None, binary=True, **_DIAG),
    Metric("boiler_fault", "Boiler fault", device_class="problem", state_class=None, binary=True),
    Metric(
        "boiler_module_connected",
        "Boiler module connected",
        device_class="connectivity",
        state_class=None,
        binary=True,
        **_DIAG,
    ),
    Metric("dhw_enabled", "Hot water enabled", state_class=None, binary=True, icon="mdi:water-boiler"),
    Metric("dhw_setpoint", "Hot water setpoint", state_class=None, **_C),
    Metric("max_heater_temperature", "Maximum boiler temperature", state_class=None, **_C, **_DIAG),
    # Air in the room, from the sensors a Toon 2 has
    Metric("humidity", "Humidity", unit="%", device_class="humidity", only_on="Toon 2"),
    Metric("sensor_humidity", "Air sensor humidity", unit="%", published=False),
    Metric("sensor_temperature", "Air sensor temperature", published=False, **_C),
    # Estimated from the VOC sensor, not measured
    Metric("eco2", "eCO2", unit="ppm", device_class="carbon_dioxide", whole=True, only_on="Toon 2"),
    Metric("tvoc", "TVOC", unit="ppb", device_class="volatile_organic_compounds_parts", whole=True, only_on="Toon 2"),
    # Energy; lt and nt are the low and normal tariff
    Metric("power_import", "Power from grid", **_W),
    Metric("power_export", "Power to grid", **_W),
    Metric("energy_import_low", "Energy from grid low tariff", **_KWH),
    Metric("energy_import_normal", "Energy from grid normal tariff", **_KWH),
    Metric("energy_export_low", "Energy to grid low tariff", **_KWH),
    Metric("energy_export_normal", "Energy to grid normal tariff", **_KWH),
    Metric("energy_house_low", "House energy low tariff", enabled=False, **_KWH),
    Metric("energy_house_normal", "House energy normal tariff", enabled=False, **_KWH),
    Metric("low_tariff", "Low tariff active", state_class=None, binary=True, icon="mdi:cash-clock"),
    Metric(
        "gas_total",
        "Gas",
        unit="m³",
        device_class="gas",
        state_class="total_increasing",
        scale=0.001,
    ),
    # The Toon gives the litres of the meter's last 5-minute step (checked against the meter's
    # history on 10 November 2026), so times 12 per hour and divided by 1000 for m³
    Metric(
        "gas_flow",
        "Gas flow",
        unit="m³/h",
        device_class="volume_flow_rate",
        scale=GAS_FLOW_SCALE,
        icon="mdi:gas-burner",
    ),
    # Not gas_total: this one counts from another start, so only its changes mean something
    Metric(
        "gas_delivered",
        "Gas meter, 5-minute history",
        unit="m³",
        state_class="total_increasing",
        scale=0.001,
        published=False,
    ),
    # Health of the Toon itself
    Metric(
        "meter_adapter_connected",
        "Meter adapter connected",
        device_class="connectivity",
        state_class=None,
        binary=True,
        **_DIAG,
    ),
    Metric("meter_adapter_health", "Meter adapter health", whole=True, icon="mdi:heart-pulse", **_DIAG),
    # A Toon 2 has no /proc/net/wireless
    Metric("wifi_signal", "WiFi signal", unit="%", icon="mdi:wifi", only_on="Toon 1", **_DIAG),
    # A Toon 1's Wi-Fi driver gives only a 0-100 level, also as wpa_cli's RSSI
    Metric(
        "wifi_rssi",
        "WiFi RSSI",
        unit="dBm",
        device_class="signal_strength",
        whole=True,
        only_on="Toon 2",
        **_DIAG,
    ),
    Metric(
        "wifi_rx_dropped",
        "WiFi packets dropped",
        state_class="total_increasing",
        whole=True,
        icon="mdi:wifi-alert",
        **_DIAG,
    ),
    Metric("clock_offset", "Clock offset", unit="s", device_class="duration", icon="mdi:clock-alert", **_DIAG),
    Metric("uptime", "Uptime", unit="h", icon="mdi:timer-outline", **_DIAG),
    Metric("memory_free", "Memory free", unit="MB", icon="mdi:memory", **_DIAG),
    Metric("memory_cached", "Memory cached", unit="MB", icon="mdi:memory", **_DIAG),
    Metric("memory_gui", "Screen software memory", unit="MB", icon="mdi:memory", **_DIAG),
    Metric("memory_web", "Web server memory", unit="MB", icon="mdi:memory", **_DIAG),
    Metric("bus_threads", "Bus threads", whole=True, icon="mdi:transit-connection-variant", **_DIAG),
    Metric("bus_fds", "Bus open files", whole=True, icon="mdi:transit-connection-variant", **_DIAG),
    Metric("load", "Load", icon="mdi:gauge", **_DIAG),
)
PUBLISHED = tuple(metric for metric in METRICS if metric.published)
METRIC_BY_KEY = {metric.key: metric for metric in METRICS}


@dataclass(frozen=True)
class Binding:
    """Where a metric lives on the bus. The device is matched on its address or its type."""

    device: str
    service: str
    variable: str
    metric: str


_TH = ("thermostatSettings", "ThermostatInfo")
_ADAPTER_GAS = r"HAE_METER_v\d+_1"
_ADAPTER = r"HAE_METER_v\d+"

BINDINGS: tuple[Binding, ...] = (
    *(
        Binding(*_TH, variable, metric)
        for variable, metric in (
            ("CurrentTemperature", "room_temperature"),
            ("CurrentSetpoint", "setpoint"),
            ("NextSetpoint", "next_setpoint"),
            ("ProgramState", "program_state"),
            ("IsPreheating", "preheating"),
            ("PresetComfort", "preset_comfort"),
            ("PresetHome", "preset_home"),
            ("PresetSleep", "preset_sleep"),
            ("PresetAway", "preset_away"),
            ("HeatingFactor", "heating_factor"),
            ("OutsideRate", "outside_rate"),
            ("LongTermOffset", "long_term_offset"),
            ("CurrentBoilerTemperature", "boiler_temperature"),
            ("CurrentBoilerReturnTemperature", "boiler_return_temperature"),
            ("CurrentBoilerSetpoint", "boiler_setpoint"),
            ("BoilerChPressure", "boiler_pressure"),
            ("BoilerBurnerHours", "burner_hours"),
            ("BoilerDhwBurnerHours", "dhw_burner_hours"),
            ("BoilerFailedBurnerStarts", "failed_burner_starts"),
            ("BoilerSuccesfulBurnerStarts", "burner_starts"),
            ("BoilerDhwBurnerStarts", "dhw_burner_starts"),
            ("BoilerPumpStarts", "pump_starts"),
            ("OTBoilerOEMFaultCode", "oem_fault_code"),
            ("OTBoilerSlaveState", "slave_state"),
        )
    ),
    Binding("elec_delivered_nt", "ElectricityFlowMeter", "CurrentElectricityFlow", "power_import"),
    Binding("elec_received_nt", "ElectricityFlowMeter", "CurrentElectricityFlow", "power_export"),
    Binding("elec_delivered_lt", "ElectricityQuantityMeter", "CurrentElectricityQuantity", "energy_import_low"),
    Binding("elec_delivered_nt", "ElectricityQuantityMeter", "CurrentElectricityQuantity", "energy_import_normal"),
    Binding("elec_received_lt", "ElectricityQuantityMeter", "CurrentElectricityQuantity", "energy_export_low"),
    Binding("elec_received_nt", "ElectricityQuantityMeter", "CurrentElectricityQuantity", "energy_export_normal"),
    Binding("elec_house_lt", "ElectricityQuantityMeter", "CurrentElectricityQuantity", "energy_house_low"),
    Binding("elec_house_nt", "ElectricityQuantityMeter", "CurrentElectricityQuantity", "energy_house_normal"),
    Binding("settingsDev", "TariffLowIndicator", "CurrentTariffLow", "low_tariff"),
    Binding("gas", "GasQuantityMeter", "CurrentGasQuantity", "gas_total"),
    # The plain gas device has no flow on a Toon with a meter adapter: it reports NaN, which is ignored
    Binding("gas", "GasFlowMeter", "CurrentGasFlow", "gas_flow"),
    Binding(_ADAPTER_GAS, "GasFlowMeter", "CurrentGasFlow", "gas_flow"),
    Binding(_ADAPTER, "ConnectedState", "IsConnected", "meter_adapter_connected"),
    Binding(_ADAPTER, "NetworkHealth", "HealthValue", "meter_adapter_health"),
    # Ambient has no humidity; Primary's is converted to the room (monitor)
    Binding("temperatureHumidityPrimary", "HumiditySensor", "CurrentHumidity", "sensor_humidity"),
    Binding("temperatureHumidityPrimary", "TemperatureSensor", "CurrentTemperature", "sensor_temperature"),
    Binding("vocSensor", "vocSensor", "eco2", "eco2"),
    Binding("vocSensor", "vocSensor", "tvoc", "tvoc"),
)


def device_matches(pattern: str, address: str, device_type: str) -> bool:
    """Whether a binding's device pattern is this device."""
    return bool(re.fullmatch(pattern, address) or re.fullmatch(pattern, device_type))


def convert(metric: Metric, raw) -> float | str | None:
    """The stored value of a raw reading; None for anything that isn't a real value."""
    if raw is None:
        return None
    if metric.text:
        return str(raw)
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number == metric.unsupported:
        return None
    if metric.whole:
        return round(number * metric.scale)
    return round(number * metric.scale, 6)


def vapour_pressure(temperature: float) -> float:
    """Saturation vapour pressure in hPa, by the Magnus formula."""
    return 6.11 * 10 ** (7.5 * temperature / (237.7 + temperature))


def room_humidity(humidity: float, sensor_temperature: float, room_temperature: float) -> float:
    """The air sensor's humidity at room temperature, as TSC works it out."""
    return round(humidity * vapour_pressure(sensor_temperature) / vapour_pressure(room_temperature), 1)


# OpenTherm's status flags of the boiler (data id 0, the slave's half). The Toon's own burner state says
# "heating" for as long as the boiler is in heating mode, also between two burns (seen on 21 December
# 2026: burnerInfo 1 with flags 2, then 10 as the flame came on). Only the flags tell those apart.
FLAG_HEATING, FLAG_HOT_WATER, FLAG_FLAME = 2, 4, 8
FLAGS_ACTIVE = FLAG_HEATING | FLAG_HOT_WATER | FLAG_FLAME


# How long the pump runs on once the heating mode ends. Measured on one boiler over a week in December
# 2026: with the flame on until the end, the supply fell to the return temperature within 40 to 66
# seconds, mostly 53, then rose a little: standing water. The return then cooled 0.02 °C a minute,
# against 0.58 while the water goes round without a flame.
PUMP_RUN_ON = 60


def boiler_flags(flags: float) -> dict[str, int]:
    """Whether there is a flame, and whether heating water goes round.

    OpenTherm has no pump status. In heating mode the pump runs, also while the flame is off; a boiler
    making hot water sends its water past the radiators' circuit. Running on after heating isn't in the
    flags: see PUMP_RUN_ON.
    """
    flags = int(flags)
    return {
        "flame": int(bool(flags & FLAG_FLAME)),
        "pump": int(bool(flags & FLAG_HEATING) and not flags & FLAG_HOT_WATER),
    }


# What burnerInfo in the thermostatInfo dataset means
BURNER_STATES = {"0": "off", "1": "heating", "2": "hot_water", "3": "preheating", "4": "error"}
