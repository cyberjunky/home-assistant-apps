# Home Assistant App: GoodWe

This app reads your GoodWe inverter over the local network and shows the live energy flow
between solar, battery, grid and home, with statistics on production, consumption, storage
and grid exchange. It also controls the battery: with the solar forecast it keeps the battery
for the evening, keeps export at zero, and tells Home Assistant when solar is going spare (to
switch on a load such as a miner once the battery is full). It runs entirely on your Home Assistant, served through ingress, and stores
everything in its own data folder.

After installing, enter the inverter's IP address on the app's Configuration tab, start it
and open **GoodWe** from the sidebar.

## How it works

```
inverter ──▶ read every 20 s ──▶ snapshots (SQLite) ──▶ dashboard (ingress)
   ▲                 │                    └──▶ daily energies, statistics
   │                 ├──▶ battery controller ◀── solar forecast (Forecast.Solar)
   │                 └──▶ MQTT discovery ──▶ Home Assistant entities and events
   └── dedicated commands only: DoD, export limit + switch (and back to General mode)
```

- **Reading.** The inverter is read every `poll_seconds` (default 20) with the
  [goodwe](https://github.com/marcelblijleven/goodwe) library. ES/EM/BP inverters speak the
  AA55 protocol over UDP through their Wi-Fi module, a small embedded stack that stops
  answering when it is polled too fast or by two parties at once, so every request the app
  makes goes through one queue, with two seconds of quiet between requests and five after a
  write. An inverter that stops answering (its Wi-Fi drops now and then) is retried with a
  growing pause, reported offline after three minutes, and reconnected automatically; the
  controller never acts on data older than two minutes.
- **Signs and names.** Whatever the inverter series, the dashboard uses one convention: grid
  power above zero is import, below zero export; battery power above zero is charging, below
  zero discharging; "home" is the whole house (on the ES the `house_consumption` field, which
  balances the flow diagram).
- **Energies.** ES inverters count no import, export, house or battery energy, and their
  "today's PV generation" counter is not solar: it leaves out what goes straight into the
  battery and keeps climbing on battery power after dark. All of these, solar included, are
  derived every five minutes by integrating the recorded power
  with a priority model (solar → home, then battery, then grid; battery → home; grid → home,
  then battery). The same integration gives the day's Sankey diagram and the battery's
  state over the day. Solar therefore misses what was produced while the app or the inverter
  connection was down. On other series, where the inverter reports such counters, the larger
  of the two wins. Everything is kept for good: the snapshots at full resolution for 14 days and
  averaged per minute after that (energies stay exact), the daily energies, the forecast
  log and the events.
- **Writing.** The controller only writes the on-grid depth of discharge
  (`set_ongrid_battery_dod`, AA55 0x0560), the grid export limit (`set_grid_export_limit`,
  0x0335) and the export-limit switch (0x0353, what SolarGo sends); the Settings page can
  switch the inverter back to General mode (`set_operation_mode`). Each is the dedicated
  command that actually sticks on the ES; a plain register write reports success and is
  silently ignored. A full charge also writes the first Eco schedule and switches to Eco mode
  for as long as it takes. The Debug section can also send the battery charge current (0x0351) by
  hand. The inverter's flash has limited write endurance, so everything writes only on a
  change of mind, the controller has a daily budget, and nothing retries in a loop. Every
  command and its result is an event, in the dashboard and over MQTT.

## Battery control

All of this is under **Settings → Battery control**; the settings are kept in the app's data
folder. The Dashboard shows what the controller is doing.

- **General mode.** Everything here assumes the inverter's work mode is *General*, which on
  the ES already self-consumes: solar goes to the house first, then into the battery, then to
  the grid, and the battery never charges from the grid (except during a *full charge*, below). The controller reads the inverter's
  settings at start and every hour; with auto-hold on, a DoD that was changed elsewhere is
  set again. In any other mode the binary sensor *Work mode not
  General* turns on and a `work_mode_not_general` event is raised; with auto-hold on, the
  app then switches the inverter back to General (at most once an hour, logged as an
  `inverter_write`), with auto-hold off it leaves the mode alone. *Settings → Inverter
  settings* has a **Back to General** button. (Backup mode does not hold
  the battery on the ES, and Eco follows its own schedule, so neither is offered.)
- **Hold / Normal.** Sets the on-grid depth of discharge (DoD): *Hold* = DoD 0, the
  battery stops discharging and the grid covers the house; *Normal* = DoD 80, the battery
  may discharge to 20% (the **discharge floor** setting). Backup mode does not hold the
  battery on the ES; the DoD does.
- **Auto-hold** (on by default). Every five minutes the controller compares the solar forecast for the
  current hour (and the live production, so a wrong forecast can't trick it) with the
  **threshold**. At or above it the battery is held, so the solar surplus goes into the
  battery and the evening runs on a full battery; below it the battery is released. That
  follows the real production window far better than sunrise and sunset. The **forecast
  offset** scales the forecast first: the Solar page shows the forecast's bias over the last
  two weeks, so +20% when production keeps beating the forecast, −20% when it falls short.
  **Release at** releases the hold once the battery reaches that state of charge, so it can
  serve the house the moment the load exceeds the production instead of sitting full for
  hours. Each DoD write is read back and re-sent up to three times; a hold that the
  inverter still ignores (discharging more than 100 W for 15 minutes) raises an event.
- **Zero export.** Keeps the grid export limit at 0 W with the limit enforced, so solar
  that neither the house nor the battery can take is curtailed. Checked on the inverter
  once when switched on and when the app starts; after that only read back when the grid
  power shows export above 150 W for 15 minutes. A limit that drifted is re-sent; a limit
  the inverter ignores raises an event instead of a pointless write. Switched off, the app
  puts back the limit there was before, or switches the limit off when it doesn't know one.
  A limit the app didn't set is left alone.
- **By price** (off by default). With [`prices`](#prices) set, auto-hold
  and zero export follow the money instead of the settings above:
  - The battery is **held** only when an hour in the next 18 is dearer than this one, by at
    least the price difference you set, and the sun isn't expected to leave solar over that
    a held battery would have no room for. With one price all day, holding earns nothing, so
    the battery is never held.
  - **Zero export** is on only while a kWh fed back costs money: when its price is lower than
    the feed-in cost.

  Without a contract for today both work as set by hand.
- **Full charge** (ES series only). In the dark months the battery can stay near its floor
  for weeks, while its cells are levelled out, and its state of charge is corrected, only near
  100%. **Charge to 100%** charges it once; **Now and then** (off by default) does that by
  itself when the battery hasn't been full for the number of days you set, from the hour you
  set, and not on a day the sun is expected to fill it.
  - The app writes the inverter's first Eco schedule, reads it back, and switches to Eco mode.
    Until the end auto-hold and zero export are left as they are. When the battery has been at
    100% for half an hour, the inverter goes back to General mode, which is checked.
  - The schedule is for today only and has an end time, so the inverter stops charging by
    itself if the app or the connection fails.
  - It stops early, or doesn't start, when the house and the battery together take more from
    the grid than you allow (for three minutes), when the battery is below 5 °C or above
    45 °C, on a fault, and when the inverter turns out not to charge. After three failures in
    a row it no longer tries by itself.
  - Try it once by hand before you switch *Now and then* on: whether an ES charges from the
    grid this way depends on its firmware. If one of the Eco schedules 2 to 4 is on, the app
    doesn't start.
  - It costs money: what is lost in charging and discharging is lost.
- **Solar surplus.** A signal for Home Assistant (the binary sensor *Solar surplus* and
  the `surplus_started` / `surplus_ended` events): **on** when the battery is full (from the
  *battery full* state of charge) and the estimated surplus is at least the **margin**; **off** when the house imports more than *off when
  importing* from the grid, drains the battery, or the battery drops 10% below full. That
  asymmetry is the hysteresis: a load you switch on because of the signal does not switch
  it off, as long as the sun carries it. Under zero export a full battery means the panels
  are curtailed and the surplus is invisible in the grid power; it is then estimated as the
  forecast's headroom above the live production. Both switches wait **debounce** seconds.
  Every day the app records how long the signal was on, how much solar went to the home
  meanwhile (the loads you switched on, plus the house), and an estimate of the solar
  curtailed under zero export; see Stats.
- **Miners.** The app switches your miners (or other surplus loads) itself, one by one,
  through their Home Assistant switches; no automation needed. List them under `miners` in
  the configuration, each with its switch, its power sensor and optionally its rated power.
  - **Start**: while the surplus signal is on, the next miner (in the order of the list)
    starts once the estimated surplus covers its draw: its rated power, or the draw the app
    learned from its sensor while it ran (the surplus margin until it knows).
  - **Stop**: once the house imports more than *off when importing* from the grid, or the
    battery discharges, for the debounce time, the miner that started last stops; then the
    next one, as long as that lasts.
  - **Stop without surplus**: a miner on auto that runs while the surplus signal is off and
    the battery isn't full also stops, the same way, whoever started it: the app, its switch
    in Home Assistant, or the miner itself after a reboot, a power cut or a firmware update.
    It would take the charge the battery should get.
  - That is the **hysteresis**: a miner starts only when the surplus carries it, and stops
    when the house actually draws from the grid or the battery, or once the surplus signal is
    off with the battery not full, not when the estimate dips. There is at most one switch per debounce period (two minutes by default), and a
    stopped miner stays off for at least five minutes.
  - Each miner can be put on **manual** on the dashboard: the app leaves it alone and you
    can start and stop it there by hand. A miner without a switch is only read; one with
    neither switch nor sensor counts as running whenever the surplus signal is on.

  The dashboard shows each miner: *running* (mining: drawing 30 W or more with its switch
  on), *idle* (powered but not mining: any power below that, or its switch off) or *off*
  (0 W); its power, today, and auto or manual and what the app
  is doing or waiting for; Stats counts each miner's hours and energy.

The charge cap of 0.1.x ("stop charging at") is gone: with zero export it only threw solar
away (braked surplus is curtailed, not exported), and LFP batteries take a full charge in
their stride. If it was braking when you updated, charging is released once at start.

## Energy prices

Set your contract under `prices` on the app's Configuration tab; *Settings → Energy prices* shows
what is set. See [Prices](#prices) for the fields. Fixed costs per day are left out, and prices
that change every hour are not supported.

The app then shows, for today, for each day and for each period, the days already recorded
included:

- **Paid**: what was bought, less what feeding back brought in.
- **Saved by solar**: solar used at home at the price of buying it, and solar fed back or
  stored at the price of feeding it back.
- **Saved by the battery**: what the battery delivered to the home at the price of buying it,
  less what the stored solar would have brought in, and less what charging from the grid cost.
  Solar that zero export would have thrown away counts as free; that is known for days recorded
  from this version on. Charging counts on the day it happens, so a day that mostly charges can
  be below zero.
- **Missed by curtailing**: what the curtailed solar would have brought in, an estimate.

Together, *paid* and both savings are what the house would have cost without solar and battery.
The energy flows come from the recorded power, so expect a small difference with your meter.

## Web Dashboard

Open it from the sidebar. It follows Home Assistant's light/dark theme (🌓 in the top bar
overrides that).

- **Dashboard** — everything live. Solar, battery, grid, home and self-sufficiency; the
  animated energy flow, which splits the live power over the paths it takes (solar → home,
  solar → battery, grid → home, …) and shows curtailment and the surplus signal; the
  battery (state of charge, power, voltage, temperature, health, BMS limits, cycles); the
  solar panels and PV strings against the forecast; what the controller is doing (work
  mode, hold, zero export, surplus, today's surplus hours and curtailment); the miners, each
  with its state, power, today and an auto/manual switch; today's energy flow as a thin Sankey (solar, battery and grid into home, battery and grid); and today's production and battery charts.
  *Battery today* also shows, dashed, what is expected of the rest of the day: from the solar
  forecast, the average use of your house at that hour in the last two weeks, and the control as
  it is set.
  **Simple / Scene** above the energy flow switches between the diagram and a drawing of the
  grid, inverter, solar panels, battery, house and miners, which also shows the time until the
  battery is full or at its discharge floor. Your browser remembers the choice.
- **Stats** — Pick a period and bar size. Energies per period, grid, battery (with cycles),
  solar surplus, curtailment and the miners' energy and hours, self-sufficiency and self-consumption; a day detail with
  the battery's state and that day's energy flow as a Sankey diagram (any recorded day);
  the solar forecast for the next days, its accuracy, yields per month and per year; records.
- **Devices** — What each device in the house draws, and a Sankey of the day down to those devices. See *Devices* below.
- **Settings** — The battery control; inverter details; the inverter's settings as read
  (work mode with *Back to General*, export limit, DoD, battery capacity and charge
  parameters); the forecast and MQTT configuration in use; data counts and exports; the
  event log; and a **Debug** section with the raw inverter data and settings, the
  controller's internals, and a form to send one of the dedicated commands by hand.

## Devices

The **Devices** view works out what your lights and appliances use without a power sensor on each of
them. It's off until you press **Start learning**.

- **How it learns.** Every time something is switched, the power of the house steps up or down. The
  app compares the two minutes before with the two minutes after, for every light, switch, fan,
  humidifier, media player and tracker in Home Assistant. One step says little, because the fridge may start in
  the same minute. Over many steps the device's own power stands out.
- **What it needs.** A device is suggested after at least 8 usable moments, if its power stands out
  clearly. It looks at up to 10 days that Home Assistant still remembers, then again every day. The app
  keeps the moments itself for 90 days, so it goes on learning about things you rarely switch.
- **Suggestions.** Nothing counts until you approve it. The ± says how sure the number is. **Change**
  lets you correct the name or the power first.
- **Ignore.** Every device has this button, also under *Not known yet*, for switches that aren't
  appliances. An ignored device is gone from the lists and the Sankey. **Ignored**, at the bottom of the
  page, opens the list to bring one back.
- **Known power.** If you measured a device or know its power, fill it in once with **Change** or, under
  *Not known yet*, with **Give its power**. The app then uses your number, and it helps to learn the others.
- **Its own power sensor.** A device with one, such as a smart plug, isn't learned: the app reads the sensor,
  so a power that changes all the time is followed. If the app didn't find it, choose it with **Change**.
  For something with a power sensor but nothing that switches, such as a Bitaxe, use **Add a device with a
  power sensor**. A miner that is in the app's options is counted already, so its sensor can't be chosen.
- **Dimmed lights.** A light that can be dimmed is learned at full brightness and counts for how bright it
  is set: at 20% for a fifth of its power. Home Assistant doesn't keep brightness in its history, so the app
  notes it itself from the moment learning is on. Until it has seen enough moments, such a light has the
  average power it was used at. A power you give a dimmable light is its power at full brightness.
- **Trackers.** For things on the network without a switch, such as a computer, home counts as on and away
  (or another zone) as off. Most integrations report away three to five minutes late, so the app leaves
  that time out when it learns, and the device counts that much too long. Phones will be in the list too:
  they show up under *Not known yet*, where you can ignore them. An ignored tracker no longer gets in the way
  of the others.
- **Appliances without a switch.** Something Home Assistant can't see being switched, such as a kettle, an
  oven or a fridge, can be recognised in the power of the house. Press **Mark an appliance without a
  switch**, click in the graph to zoom in, and drag across a run, from where the power rises to where it
  falls. Mark two runs or more, of the last 10 days. **Look for more runs** shows which others the app finds
  with that: check them in the graph, and add the appliance if they are right. It works for what is simply on
  or off and draws about 50 W or more. An oven that heats in turns: mark each stretch by itself. Something whose
  power goes up and down during its whole program, such as a washing machine, can't be recognised; the app says
  so. Two appliances that draw the same and run equally long can't be told apart.
- **Per room.** The energy of your approved devices added up per Home Assistant area, for the day on screen,
  with what each room draws now. A device without an area is under *No room*.
- **Switched together.** Devices that always go on and off together can't be told apart, so they are
  one line with their power together.
- **The Sankey.** Home is split into your approved devices, the miners, **Always on** (the level the
  rest of the house hardly ever goes under) and **Not known** (the rest). Today's numbers are worked
  out every five minutes. When you approve a device, the last nine full days are worked out too, as far as Home
  Assistant still has their history.

What to expect: the power is an average while the device is on. For a washing machine
the energy is an estimate. Below about 20 W a device often disappears in the noise of the house, and a
device Home Assistant can't see being switched ends up, until you mark it, in *Always on* or *Not known*.

## Configuration

| Option | Default | Description |
|--------|---------|-------------|
| `inverter.host` | | IP address or host name of the inverter's Wi-Fi/LAN module. Give it a fixed address in your router |
| `inverter.poll_seconds` | `20` | Seconds between reads. 20 is safe for the ES; faster polling can make its network stack stop answering for a while |
| `forecast.enabled` | `true` | Fetch the solar forecast (needed for auto-hold and the surplus estimate under zero export) |
| `forecast.latitude` / `longitude` | `0` | Location of the panels; `0` uses Home Assistant's home location |
| `forecast.panels` | one group of 4 kWp | One entry per roof side, for the panels facing the same way: `name`, `kwp` (peak power), `tilt` (0 = flat, 90 = vertical), `azimuth` (0 = south, −90 = east, 90 = west) |
| `miners` | none | The miners the app switches with the solar surplus, one entry each (up to 8), see below |
| `prices` | none | Your energy contracts, one entry each, see below |
| `currency` | `EUR` | The currency of the prices |
| `log_level` | `info` | `debug`, `info`, `warning` or `error` |

### Miners

```yaml
miners:
  - name: S19 left
    switch: switch.s19_left_mining      # turned on and off by the app
    sensor: sensor.s19_left_power       # what it draws, in W or kW
  - name: S19 right
    switch: switch.s19_right_mining
    sensor: sensor.s19_right_power
    power_w: 1450                       # optional
```

| Field | Description |
|-------|-------------|
| `name` | How the miner is called on the dashboard, in Stats and in Home Assistant; every miner its own name |
| `switch` | The entity that starts and stops it: a `switch.…`, `input_boolean.…` or anything with `turn_on` / `turn_off`. Without one the app only reads the miner |
| `sensor` | Its power sensor (W or kW): whether it runs and what it draws |
| `power_w` | Optional. Its rated power in W, used to decide whether the surplus covers it. With a sensor the app learns the draw itself; set it only to start with a known value |

While a switch is unavailable in Home Assistant the app leaves that miner alone: its position
isn't known, and Home Assistant would ignore the command. Start and Stop on the dashboard then
say so. It takes part again as soon as the switch is back. The dashboard names the entity.
A switch that is *unknown* does take commands: the app can start that miner, and by hand you get
both buttons.

### Prices

```yaml
prices:
  - start: "2026-01-01"
    name: Two tariffs
    electricity_low: 0.26
    electricity_normal: 0.29
    return_cost: 0.02           # no return price: net metering
  - start: "2027-01-01"
    name: Fixed, one year
    electricity_normal: 0.28    # one price for the whole day
    return_normal: 0.07
```

| Field | Description |
|-------|-------------|
| `start` | The first day of these prices |
| `name` | Optional. Shown in Settings |
| `electricity_normal` | What a kWh from the grid costs in the normal tariff, or the single price |
| `electricity_low` | Optional. The low tariff; leave it out with one price for the whole day |
| `return_normal` | What a kWh to the grid earns. **Left out, it is the same as the price from the grid (net metering)**, so fill it in once net metering ends |
| `return_low` | Optional. The same in the low tariff; left out, it is `return_normal` |
| `return_cost` | Optional. What your supplier charges for a kWh to the grid. Leave it out when it is already taken off the price above |
| `low_from`, `low_to` | Optional. The hours between which the low tariff applies; 23 and 7 |
| `low_weekend` | Optional. Whether the low tariff applies all weekend; on |

Use prices including VAT and energy tax. Each entry applies until the next one starts, so add an
entry when your prices change instead of changing an old one. The field names are those of the
Toon app. Restart the app after a change.

### MQTT

With Home Assistant's Mosquitto broker app installed nothing needs to be set: the broker is
found automatically. For another broker fill in `host`, `port`, `user` and `password`.
`enabled: false` turns MQTT off; `base_topic` and `discovery_prefix` change the topics.

The inverter becomes a device named after its model with:

- **Sensors** — solar power (and per string), solar today and total, grid power (above zero
  = import), grid import and export today and total, grid voltage and frequency, battery
  power (above zero = charging), battery state of charge and health, voltage, current and
  temperature, battery charged and discharged today and in total, battery cycles and
  capacity, battery mode, home power and home today, backup power, inverter temperature,
  work mode (General, Off-grid, Backup, Eco), energy mode, grid mode, error codes, run
  hours, battery hold (`held` / `discharging`), depth of discharge, the auto-hold decision,
  the solar surplus in watts, solar surplus today (hours) and the solar used during it,
  curtailed power and curtailed today (estimates), and the forecast for today, tomorrow and
  this hour; with miners configured also their power, hours today and energy today in
  total, and the power of each miner
- **Diagnostic sensors** — everything else the inverter reports: PV1 and PV2 voltage and
  current, grid current, meter power factor and grid status, the inverter's output and
  total power, home total, the battery's status, BMS charge and discharge limits, warning
  and error, the diagnosis, and from the settings the export limit, SoC protection and the
  charge and discharge voltage and current. The PV modes, meter status, backup output
  (voltage, current, frequency, power, mode), effective work mode, relay control, backup
  supply and the four Eco schedules are added disabled; switch them on in Home Assistant
  when you want them
- **Binary sensors** — inverter connected, **solar surplus**, battery held, auto-hold,
  zero export, exporting, work mode not General, fault; with miners configured, *running*
  for all of them and for each miner
- **Events** — an event entity whose `event_type` is one of the app's events, with the
  message and details as attributes

The state is one retained JSON message on `goodwe/state`, sent when something changed
(about once per poll); events go out on `goodwe/event` as they happen; `goodwe/status` is
`online` while the app runs.

### Event types

`inverter_online`, `inverter_offline`, `inverter_write`, `inverter_write_failed`,
`work_mode_changed`, `work_mode_not_general`, `hold_applied`, `hold_released`,
`hold_violation`, `hold_violation_recovered`,
`zero_export_set`, `export_violation`, `export_violation_recovered`,
`write_budget_exhausted`, `fault_detected`, `fault_cleared`, `grid_outage`, `grid_restored`,
`export_released`, `full_charge_started`, `full_charge_done`, `full_charge_stopped`,
`battery_full`, `battery_low`, `surplus_started`, `surplus_ended`, `miners_started`,
`miners_stopped` (one miner, named in the message and the `miner` attribute),
`miner_switch_failed`.

A Telegram message for every command the app sends and every alert, as a Home Assistant
automation (replace the entity id with yours):

```yaml
triggers:
  - trigger: state
    entity_id: event.goodwe_gw3648d_es_events
conditions:
  - condition: template
    value_template: >-
      {{ trigger.to_state.attributes.event_type in
         ['inverter_write', 'inverter_write_failed', 'hold_violation', 'export_violation',
          'inverter_offline', 'fault_detected', 'surplus_started', 'surplus_ended'] }}
actions:
  - action: notify.telegram
    data:
      message: "{{ trigger.to_state.attributes.message }}"
```

To switch a load on solar surplus, trigger on `binary_sensor.<device>_solar_surplus` instead,
or build your own rule from the surplus, state of charge and grid power sensors.

## Privacy

The app runs entirely on your Home Assistant. It has no cloud service of its own, no
analytics and no telemetry.

### What it fetches

| From | What | Why |
|------|------|-----|
| Your inverter (local network) | Runtime data every poll; the settings at start and every hour (work mode, capacity, export limit), when you read them, and when the controller verifies a write | The dashboard, the statistics and the controller |
| Forecast.Solar (`api.forecast.solar`) | The hourly production estimate for your location and panels, every 30 minutes | The forecast, auto-hold and the surplus estimate (`forecast.enabled`) |
| Open-Meteo (`api.open-meteo.com`) | Hourly irradiance for your location, only when Forecast.Solar fails | The same, as a fallback |
| Home Assistant | Your home location (when the options leave it at 0), time zone, and the MQTT broker's address and login | The forecast, local days, publishing entities |
| Home Assistant | With learning on, once a day: the names, rooms and on/off history of your lights, switches, fans, humidifiers, media players and trackers, and the power sensors on them. The brightness of your dimmable lights, as it changes. The names of your power sensors, when you are about to choose one. For the devices you approved: their history every five minutes, and their state while you look at the Devices view | The Devices view |

### What it stores

Everything is in the app's private storage (`/data`), part of Home Assistant backups of
the app: `goodwe.db` (snapshots, kept for good and averaged per minute after 14 days, daily energies, the forecast log, the
events, your devices with what was learned about them, and how bright your dimmable lights were set), `devices.json` (whether learning is on, and where it is), `control.json` (the battery control settings and state), `full_charge.json` (the full charge that runs, and when the battery was last full) and
`forecast_cache.json`.

**Settings → Data** has a **Database backup** download, and a **Danger zone** that deletes everything recorded (days, snapshots, events, forecast comparisons, and your devices with what was learned about them) after you type DELETE. Your options, the battery control settings and the inverter are not touched, and recording starts again from now.

### What it sends

| To | What | When |
|----|------|------|
| Your inverter | The dedicated commands, only when you press a button or the controller changes its mind | See Battery control |
| Forecast.Solar / Open-Meteo | Your coordinates (four decimals) and each panel group's kWp, tilt and azimuth | With the forecast on |
| Your MQTT broker | The inverter's state and the events | With MQTT on and a broker available |
| Google Fonts | A request for the IBM Plex fonts, from your browser | When the dashboard loads; without internet it falls back to system fonts |

**Access.** The dashboard is only reachable through Home Assistant (ingress); under the
Supervisor the app refuses any other client. Only signed-in Home Assistant users can see
the data or change inverter settings.

## Good to know

- Built and tested on a GoodWe GW3648D-ES (platform ES, AA55 protocol). The battery
  control commands are confirmed there; other series are read fine, but the export-limit
  switch and the charge-current command are only sent to ES inverters.
- On the ES, *Self-use* and *Peak shaving* modes do not exist (General mode already
  self-consumes) and are not offered. *Backup supply* can only be switched in SolarGo.
- Statistics start when the app starts recording. The energy flow and the day detail need
  snapshots, kept for good (averaged per minute after 14 days; about 150–200 MB a year at the
  default 20 s poll); the daily totals are kept forever.
- A short discharge while held is normal: when production sits just under the house load
  the inverter hunts around the balance point for a few minutes. Only a sustained one
  counts as a violation.

## Requirements

- Home Assistant with Supervisor, on a 64-bit system (`amd64` or `aarch64`)
- A GoodWe inverter reachable on the local network (its Wi-Fi or LAN module, UDP port 8899)
- For the entities: an MQTT broker (the Mosquitto broker app) and Home Assistant's MQTT
  integration

## Development

No inverter needed: `tools/mock_inverter.py` is a stand-in ES inverter that runs a sunny
day on fast-forward, with a house and a battery that follow the DoD, charge current and
export limit written to it.

```bash
pip install goodwe aiohttp "paho-mqtt>=2.1" ruff
mkdir -p /tmp/goodwe && echo '{"inverter": {"host": "mock"}, "forecast": {"enabled": true, "latitude": 52.1, "longitude": 5.1, "panels": [{"name": "Roof", "kwp": 4}]}, "mqtt": {"enabled": false}}' > /tmp/goodwe/options.json
GOODWE_MOCK_INVERTER=tools.mock_inverter GOODWE_DATA_DIR=/tmp/goodwe MOCK_SPEED=60 python3 -m src   # http://localhost:8099
```

`MOCK_SPEED` is how many simulated seconds pass per real second. `./lint.sh` checks
formatting and lint; `./lint.sh fix` fixes what it can.

## Credits

- [goodwe](https://github.com/marcelblijleven/goodwe) — The inverter protocol library
- [Forecast.Solar](https://forecast.solar/) and [Open-Meteo](https://open-meteo.com/) — Solar forecasts

This app is an independent project. It is not affiliated with, endorsed by or sponsored
by GoodWe Technologies Co., Ltd.
