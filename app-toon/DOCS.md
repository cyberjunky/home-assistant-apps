# Home Assistant App: Toon

Toon logs what a rooted Toon thermostat knows and shows it in a dashboard, served through ingress, and publishes it to Home Assistant over MQTT. From the Dashboard it can also control the thermostat.

## Setup

1. Make sure you can log in to your Toon over SSH, as root.
2. Enter the Toon's address and root password under `ssh` in the app's configuration.
3. Start the app and open **Toon** from the sidebar.

The Toon appears in Home Assistant by itself when an MQTT broker is available. Without the Mosquitto app, enter a broker under `mqtt`.

## Configuration

| Option | Default | What it does |
|---|---|---|
| `ssh.host` | | Address of the Toon |
| `ssh.port` | `22` | SSH port |
| `ssh.username` | `root` | SSH user |
| `ssh.password` | | SSH password |
| `ssh.trust_new_host_key` | `false` | Accept a changed SSH key of the Toon. Turn it on once after reinstalling the Toon's software, then off again |
| `import_history` | `true` | Read the history the Toon keeps itself into the database |
| `raw_retention_days` | `90` | How long every single sample is kept. Hourly values are kept for good |
| `mqtt.*` | | Broker details; empty uses the broker Home Assistant knows |
| `prices` | | Your energy contract's prices, for the costs. See [Prices](#prices) |
| `log_level` | `info` | Amount of logging |

## How it works

```
Toon: message bus (1337) ──SSH──▶ monitor ──▶ SQLite ──▶ dashboard (ingress)
      read-only command  ──SSH──▶    │
                                     └──▶ MQTT discovery ──▶ Home Assistant entities
```

- **One connection.** The Toon's message bus only listens on the Toon itself, so everything goes through one SSH session. The Toon's web server isn't used at all.
- **Old algorithms.** A Toon runs Dropbear 0.51, which only speaks algorithms that are considered weak today. The app enables them for this connection only. Keep this connection inside your own network.
- **Reconnecting.** A dead connection is noticed within about 80 seconds by SSH keepalives, or sooner when it is closed. The app then retries after 5 seconds, backing off to once a minute. A refused password or a changed SSH key is retried every 5 minutes.
- **Reading.** The bus pushes changes as they happen, and the app also asks for the thermostat's dataset every 10 seconds and all other values every 5 minutes.
- **Clock.** Live values get the time they were received, so a wrong clock on the Toon doesn't affect them.

## The dashboard

**Dashboard** shows what matters right now: room and setpoint, the burner, water pressure, power and gas today, a picture of the heating system with its temperatures, the thermostat's preset and program with the next change, the boiler's state, and the last 24 hours in charts.

**Simple / Scene** above the heating system switches between the diagram and a drawing of the house: gas meter, boiler, pump, radiator, tap, thermostat and water pressure, with pipes that move while something flows. Your browser remembers the choice.

**Pump and flame.** The Toon calls the burner "heating" for as long as the boiler is in heating mode, also between two burns. The boiler's own status flags tell more: whether there really is a flame, and whether the boiler is in heating mode with the water going round. The app uses them for the flame and the pump in both views, the *Flame* and *Heating water circulating* entities, the pump and flame timeline of the last 24 hours and of any recorded day, and the burner times and starts in the statistics. OpenTherm has no pump status, so "pump on" means the boiler is in heating mode and not making hot water. After heating ends the pump counts as running for one more minute. That is how long it was on the boiler this was measured on, by its temperatures; yours may differ. The timeline leaves that minute out. The supply and return temperatures stay visible with the pump off: they are of the water standing in the boiler. A boiler that doesn't report the flags shows no pump status, and its burner state decides about the flame.

**Hot water enabled**, a sensor in Home Assistant, is what the Toon reports. It can be off in Sleep and Away while the tap still gives hot water, so the pages of the app don't use it.

A notice appears when something needs attention: the Toon can't be reached, its clock is more than 2 minutes off (its week program then runs late or early as well), or the water pressure is under 1 bar. Usual is 1 to 2 bar, but go by your boiler's manual.

When the boiler reports a fault, a red **Boiler fault** banner shows two codes and the water pressure:

- **Code on the Toon** is the number the Toon's own screen shows with the fault ("Errorcode" or "ketelstoring"). It comes from the Toon's `errorFound`.
- **Boiler's own code** is the fault code the boiler sends over OpenTherm (`OTBoilerOEMFaultCode`). Your boiler's manual says what it means.

Both are shown exactly as the Toon gives them. 255 also appears while nothing is wrong, so on its own it doesn't tell what the fault is: check the boiler's own display. The banner shows the water pressure because low pressure is a common cause.

**Electricity** and **Gas & heating** are for analysis, over any period and per day, week, month or year. Both pages share the period you choose.

**Electricity:**

- **Electricity:** from and to the grid per tariff, power, the night base load, and the costs.
- **Trends:** when electricity is used, per weekday and hour, and the share of the low tariff.
- **Day detail:** power from and to the grid on one day.
- **Records and values** for electricity, and **Export**.

**Gas & heating:**

- **Gas:** per period, compared with a year earlier, the costs, and when gas is used per weekday and hour.
- **Heating:** room temperature against setpoint and all the boiler's temperatures, with their lowest, average and highest values.
- **Boiler:** its hour counters, burner time per state, burner starts and short runs, modulation, supply and return temperature while heating, supply above setpoint, the share of heating time with a return under 55 °C (where a condensing boiler can condense), failed starts, the water pressure with its trend, and a log of boiler faults with their codes and the lowest pressure during each.
- **Day detail:** gas per hour, the boiler, the room and the water pressure of one day on the same time scale, with the burner's periods marked.
- **Records and values** for gas and heating.
- **Export:** the table per period, all samples or all hourly values of the chosen period as CSV, electricity, gas and heating together. It's the same on both pages.

Burner starts, burner time and the temperatures while heating are worked out from what the app records, so they start at the first day it runs this version. A day with little data shows little. Use is worked out from meter readings: a meter reading that drops (a replaced or reset meter) and a gap of more than 3 days give no value for that interval, rather than one big jump. "Last top-up seen" is an estimate from the day's lowest pressure over several days.

**Optimizer** says what your measurements mean and what you could change. See [Optimizer](#optimizer).

**Info** shows the Toon's own health with its charts, the connection history, and the app's configuration without passwords. Change the configuration in the app's page in Home Assistant.

The **Connection history** table shows each time the Toon could not be reached:

| What happened | Meaning |
|---|---|
| Restarted | The Toon's uptime shows that it rebooted during the outage |
| Connection lost | The Toon kept running and only the connection was gone: network, WiFi or SSH |
| App was stopped | The app itself wasn't running, so nothing is known about this period |

**Memory free before** is the last value before the outage. Together with the charts for the Toon's memory and bus threads, this helps to find out why a Toon hangs.

## History

The Toon keeps its own history files: meters and burner minutes up to 10 years back per day and 5 years per hour, power per 5 minutes for 31 days, and thermostat values per minute for 30 days. It keeps no thermostat values longer than that; from the day you install this app, the app keeps them itself. History is read in small pieces with a pause in between, which takes up to an hour and continues where it was after an interruption, also for files added by a later version.

History has the Toon's own timestamps, so a Toon with a wrong clock has its history off by that much. The exception is gaps, which are read back with the clock offset of that moment taken out.

### Gaps

The Toon keeps logging while it can't be reached, so the app fills what it missed. After every connect it looks for gaps in what it stored and fetches those stretches from the Toon. This covers outages, and also the app being stopped or restarted, for example by an update. The **Fetch missing history** button under **Info → Connection history** does the same on request. It only reads from the Toon, and live values stay as they are.

Filled: room temperature, setpoint, boiler setpoint, water pressure and the program state per minute, and power and gas per 5 minutes, as far back as the Toon keeps them (about 30 days). Gas per hour and gas flow on the day timeline are worked out from the gas meter's readings for those hours. Supply and return temperature, modulation and the burner state can't be filled, because the Toon keeps no history of them.

## Sensors you may expect but won't find

- **Burner starts, hot water burner starts, pump starts** are off by default in Home Assistant, because a boiler that doesn't support them reports nothing useful.
- **A measured pump status:** OpenTherm has none, see *Pump and flame* above.
- **Outside temperature, hot water temperature, fan speed:** the Toon doesn't appear to read these from the boiler.

## Limitations

- Tested on one Toon 1 with firmware 6.3.30, an OpenTherm boiler and a meter adapter. A Toon with a different setup may lack some values; please report what you find.
- Controlling the thermostat isn't in this version.

## External sensors

Add Home Assistant sensors under the app's **Configuration**, for example 1-wire sensors on your pipes:

```yaml
outside_temperature: sensor.outside_temperature
external_sensors:
  - name: Radiators supply
    entity: sensor.pipe_supply
  - name: Radiators return
    entity: sensor.pipe_return
```

They are read once a minute and stored like the Toon's own values: every reading for the days under `raw_retention_days`, and hourly values for good. Each gets a tile on the Dashboard, and they appear in the charts there and on the Gas & heating page: the outside temperature with the room, other temperatures with the boiler, and other units in a chart of their own. The table of measured values and the CSV exports include them too. Keep a sensor's name once set, because its history is stored under it.

## Boiler energy

**Energy in gas** on the Gas & heating page is measured: the gas you used times `gas_kwh_per_m3`. The default of 9.77 kWh per m³ is the upper heating value of Dutch gas, and your energy bill may show a slightly different number.

**Heat, estimated** is not measured. It assumes a typical condensing boiler: about 97% of that energy at a return temperature of 30 °C or lower, down to about 88% at 55 °C or higher. It doesn't know your boiler, or how much went to hot water. Return temperatures are only recorded from version 0.2.0 on, so over a longer period the estimate applies recent temperatures to older gas use.

Measuring the heat itself takes the water's flow as well as its temperatures: heat is flow times the difference between supply and return. Sensors on the pipes give you the temperatures, which the Toon already reports for the boiler, but not the flow. For a real figure you need a flow meter or a heat meter.

## Optimizer

The Optimizer looks at the last four weeks and gives advice. It never changes anything by itself, and the app can't set your boiler: you do that on the boiler.

It needs the outside temperature: set `outside_temperature` to a sensor in Home Assistant. Without it only the advice about the boiler's water can appear. With a gas price in [`prices`](#prices) you see the savings in euro as well as in m³. An amount per year needs a whole year of gas readings.

### Advice

Each piece of advice appears only when your measurements call for it, and goes away when there is nothing left to gain. While the page is open it looks again every ten minutes. Advice that wasn't there on your last visit is marked **new**.

| Looks for | How the saving is worked out |
|---|---|
| Starting Sleep earlier | The heat model, with every evening an hour earlier |
| A lower Comfort temperature | The heat model, with half a degree less during those hours |
| Cooler heating water | How many degrees cooler the return would be, and what a condensing boiler typically gains from that. It goes in steps: after 60 °C comes 55, then 50. Not advised when the room doesn't always reach its temperature |
| A lower night temperature | The heat model, with one degree less at night |
| Nights the heating stayed on | The heat model, with those nights like your other nights |
| Tap water kept hot | The gas of short burns for hot water between 1:00 and 5:00, taken over a whole day |
| Heating in mild weather | The gas burned for heating while it was 16 °C or warmer outside |

**The heat model** is a small calculation of your house: how fast it loses heat, how much the rooms, walls and floors hold, and the free heat from sun, people and appliances. Once a day the app fits it to the last two weeks, until it follows your measured room temperature. Then it runs your own schedule and the changed one in the same weather; the difference is the saving. This way it also counts that a house stays cooler for hours after a lower temperature. It needs at least five days in a row without gaps. When it can't follow your room temperature well enough, there is no advice about temperatures and times.

The savings are estimates. The boiler's efficiency isn't measured: that would take a heat meter. Savings that overlap can't be added up exactly, so the total is rough as well.

**Checked** shows what is fine and what to watch: the return temperature, the difference between supply and return, whether the room reaches its temperature, failed burner starts, short burns and water pressure.

### Your house

- **Gas against the outside temperature:** one dot per day, from 7:00 to 7:00, with the line your house normally follows.
- **Cooling in the evening:** the room in the first three hours after the temperature is set lower.
- **On a cold day:** the gas and the heat your house needs at 0 and −10 °C. The colder the days that were measured, the better this gets.
- **Ready for a heat pump?** Whether heating water of 50 °C keeps the house warm. It needs at least three days of 3 °C or colder with the boiler's water at 50 °C.

### Tests

A test shows whether a change really helped. Make a change, start the test with the day you changed it, and leave it for about three weeks. The app compares your gas with the three weeks before, for the same weather, and says whether the difference is more than what your days normally differ. At least seven heating days before and after are needed.

**Several changes in one test:** tick all of them. The result is for all of them together: one gas meter can't tell which change saved how much. Next to it is what the app calculated beforehand for each change. Together they save more than each alone, so the difference shows more clearly. Do you want to know what one change does? Then test it by itself.

Only one test can run at a time. While it runs, the Advice page marks what you are testing, and the other **Test this** buttons are away until it ends.

When you end a test, say whether you keep the change or put it back. The result is saved; the day of the change itself doesn't count. **Delete all recorded data** on the Info page deletes the tests too.

## Prices

With prices in `prices`, the Electricity and Gas & heating pages show what was used costs, and the Dashboard shows the costs of today. Each entry applies from its `start` date until the next one starts, so the costs of the past keep the prices of their own time. Add an entry when your prices change; don't change an old one.

| Field | What it is |
|---|---|
| `start` | The first day of these prices, for example `2026-01-01` |
| `electricity_low`, `electricity_normal` | € per kWh from the grid, low and normal tariff |
| `return_low`, `return_normal` | € per kWh to the grid. Empty is the price from the grid (net metering, in the Netherlands until 2027) |
| `electricity_fixed_per_day` | Standing charge and network costs for electricity per day, minus the energy tax credit per day. May be negative |
| `gas` | € per m³ |
| `gas_fixed_per_day` | Standing charge and network costs for gas per day |

Use prices including VAT and energy tax, as on your contract. Fixed costs count for every day with readings. Days before the first `start` have no costs.

## Backup

**Info → Database backup** downloads a copy of all recorded values while the app keeps running. Your options and passwords aren't in it.

The **Danger zone** under it deletes everything recorded (values, hourly history, outages and the history of your external sensors) after you type DELETE. Your options are not touched. The app then fetches the Toon's own history again and records from now.

## Controlling the thermostat

The Thermostat panel on the Dashboard has controls:

- **− and +** change the setpoint by 0.5 °C, between 6 and 30 °C. A row of presses counts as one change. At the temperature of a preset, that preset becomes active.
- **Comfort, Home, Sleep and Away** switch to that preset until the next change in the week program.
- **Turn on, Turn off and Back to program** control the week program.

Set `read_only: true` to remove the controls and refuse changes. The controls also disappear while the Toon isn't connected.

### Presets and week program

The **Program** page changes what the Toon's own program screen changes:

- **Presets:** the temperatures of Comfort, Home, Sleep and Away, in steps of 0.5 °C between 6 and 30 °C. Each card shows how many hours a week the program spends in that preset. **Save presets** sends them to the Toon.
- **Week program:** each day as a bar from 00:00 to 24:00, coloured per preset, with a line at the current time. Choose a day to change its switch times: the time, and the preset from then on. A preset lasts until the next switch time, also past midnight, so a day starts in the preset of the day before. **Copy to** gives other days the same switch times. **Save program** sends the whole week.

The page keeps the Toon's own limits: at most 6 switch times a day, in steps of 10 minutes and at least 30 minutes apart, and at least two different presets in the week. Nothing changes on the Toon until you save; **Undo** goes back to what the Toon has. After saving, the app reads the program back from the Toon and reports an error if it didn't keep it. A holiday set on the Toon stays as it is, and the holiday temperature is set on the Toon itself.

With `read_only: true` the page shows the presets and the program but can't change them.

### In Home Assistant

With MQTT, the Toon device also has a **Thermostat** climate entity, so it works with the thermostat card, voice assistants and automations. It replaces the toon_climate integration:

| In Home Assistant | On the Toon |
|---|---|
| Target temperature | The setpoint, as with − and + |
| Preset Comfort, Home, Sleep, Away | That preset until the next change in the week program |
| Mode **Auto** | The week program on, or back to the program after a temporary change |
| Mode **Heat** | The week program off: the Toon holds the setpoint |
| Action Heating / Idle | Heating while the burner heats or preheats; idle when it's off or making hot water |

Holiday mode shows as no preset. Changes go through the same checked commands as the Dashboard's controls, and the new state shows within a few seconds. A change the Toon refuses is logged in the app's log. With `read_only: true`, the entity only shows the state and accepts no changes.
