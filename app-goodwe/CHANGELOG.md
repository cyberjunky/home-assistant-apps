# Changelog

## Unreleased

**After updating:** if you filled in a contract in the app, enter it again under `prices` on the app's Configuration tab; the one in the app is no longer used.

- **Energy prices in the configuration:** your contracts are now under `prices`, with the same field names as in the Toon app, instead of in the dashboard. New: a separate return price for the low tariff. Settings shows what is set.
- **Fixed:** self-sufficiency dropped, down to 0%, while the battery was charged from the grid. That energy now counts when the battery delivers it to the house.
- **Fixed:** the expected rest of the day under *Battery today* showed an empty battery as held.

## 0.6.0

**After updating:** reload the GoodWe page once. Nothing changes in how your battery is controlled until you switch it on, except the fix for zero export below.

- **Energy prices:** fill in your contract under *Settings → Energy prices* (one price or a normal and a low rate, feeding back, net metering). The dashboard and Stats then show what you paid and what the solar panels and the battery saved, also for the days already recorded. With MQTT on, they are sensors too.
- **Control by price:** *Follow the prices* holds the battery only when a later hour is enough dearer, and keeps the export at zero only while feeding back costs money.
- **Full charge** (ES series): *Charge to 100%* charges the battery once, slowly, also from the grid, and *Now and then* does that by itself when the battery hasn't been full for a while. Try it once by hand first: whether it works depends on the inverter's firmware.
- **Dashboard:** *Control* is a list with the state of each part, the battery shows the kWh stored and how much of what went in came back out, and *Battery today* also shows what is expected of the rest of the day.
- **Fixed:** switching zero export off left the inverter's export limit at 0 W. The app now puts back the limit there was, or switches it off.
- **Fixed:** Stats showed today's import as export too, until the day was over.
- **Fixed:** on newer ES firmware the Eco schedules and fast charging were shown as zeros instead of what the inverter has.

## 0.5.1

**After updating:** reload the GoodWe page once.

- **Devices:** *Not known yet* has pages of 25 devices, with *Previous* and *Next*, instead of only the first 50 and "search to find one". Searching still looks through all of them.

## 0.5.0

**After updating:** reload the GoodWe page once. If you gave a dimmable light its power yourself, check it: that number now means its power at full brightness.

All in the **Devices** tab:

- **Mark an appliance without a switch:** for something Home Assistant can't see being switched, such as a kettle, an oven or a fridge. Drag across a few of its runs in the graph of the house's power; the app shows which other runs it finds with that, and you add it if they are right. It suits what is simply on or off and draws about 50 W or more. A washing machine, whose power goes up and down during its program, is refused.
- **Dimmed lights:** a light at 20% now counts for a fifth of its power. Home Assistant doesn't keep brightness in its history, so the app notes it itself from now on, for your dimmable lights only. Until it has seen a light being switched often enough, that light keeps its average.
- **Choose a power sensor:** *Change* lets you pick a device's own power sensor, so a power that changes all the time is followed. *Add a device with a power sensor* is for something without a switch, such as a Bitaxe. Miners in the app's options are counted already, so their sensors are refused.
- **Trackers:** things on the network without a switch, such as a computer, can be learned from their device tracker: home is on, away is off. Phones show up under *Not known yet*; ignore them there.
- **Per room:** the energy of your devices per Home Assistant area, for the day on screen, and what each room draws now. A device you move to another area moves along.
- **Fixed:** a power sensor that reports a step some seconds before or after the inverter no longer leaves a false spike, which got in the way of learning the other devices.

## 0.4.1

**After updating:** nothing to do.

- **Ignore on every device:** also under *Not known yet*, for switches that aren't appliances. An ignored device is gone from the lists and the Sankey, and stays away when the app looks again.
- **Bring back:** *Ignored*, at the bottom of the Devices tab, opens the list of ignored devices. One you bring back goes to the suggestions or to *Not known yet*.
- For an approved device, **Ignore** in the list replaces *Remove* under *Change*.

## 0.4.0

**After updating:** nothing changes until you open the new **Devices** tab and press **Start learning**.

- **What each device uses, without a power sensor on it:** when something is switched, the power of the house steps up or down. The app compares those steps with the lights, switches, fans, humidifiers and media players in Home Assistant and suggests what each of them draws. It starts with the history Home Assistant still has and looks again every day.
- **You decide:** nothing counts until you approve it. You can change the name or the power, or ignore a device.
- **Known power:** if you measured a device or know its power, fill it in once. The app uses your number, also to learn the others.
- **Devices with their own power sensor**, such as a smart plug, are read from that sensor.
- **A Sankey down to the devices:** from solar, battery and grid to the home, and on to each approved device, the miners, what is always on, and what isn't known. For any day since you approved them, and up to nine days before.
- **Delete all recorded data** in Settings also removes your devices and what was learned about them.

## 0.3.19

**After updating:** nothing to do.

- **Start and Stop are back** for a miner on manual whose switch is unavailable; 0.3.18 took them away. If Home Assistant can't reach the miner, the app now says so when you press one.
- **Finds the MQTT broker later too:** the app asked Home Assistant for the broker only when it started. Was the broker not running yet, for example after a restart of the whole machine, or did its login change afterwards, then the app stayed disconnected from MQTT until you restarted it. It now keeps looking, every 30 seconds.

## 0.3.18

**After updating:** nothing to do.

- **A miner whose switch is unavailable is left alone:** Home Assistant ignores a command for such a switch, but the app counted on it and kept using the last position, with a Stop button next to "unknown". Now it shows no buttons and doesn't switch that miner until the switch is back; the next miner in line can get the surplus.
- **A switch that is unknown** still takes commands, so the app can start that miner, and by hand you get both Start and Stop.

## 0.3.17

**After updating:** nothing to do. The dashboard looks the same until you choose **Scene** above the energy flow.

- **The energy flow as a scene:** a **Simple / Scene** switch above the energy flow. Scene draws the grid, inverter, house with its solar panels, battery and, if you have them set up, the miners, with dashes and arrows that move along the cables: faster with more power. Your browser remembers the choice.
- **New in the scene:** the time until the battery is full or at its discharge floor at the power of this moment, and today's self-sufficiency as a ring.

## 0.3.16

**After updating:** nothing to do. A miner you want to keep running without a solar surplus needs to be on manual on the dashboard.

- **Miners stop without a surplus while the battery charges:** a miner on auto that runs while there's no solar surplus and the battery isn't full now stops, one by one after the debounce time, whoever started it: the app, its switch in Home Assistant, or the miner itself after a reboot, a power cut or a firmware update. Before, the app only stopped a miner when the house imported from the grid or the battery discharged, so a miner whose draw the panels still covered kept running on the battery's charge.

## 0.3.15

**After updating:** nothing to do, unless you still use the option name `planes` from 0.1.x: it is no longer read.

- **No leftovers of 0.1.x:** the app no longer reads the 0.1.x option name `planes`, releases the charge brake 0.1.x set, or removes 0.1.x's old entity.
- **No Supervisor API access:** the app no longer asks for access to the Supervisor API; it never needed it.
- **Start-up in the current s6-overlay layout:** the app's services are defined the way Home Assistant's base images expect now. They start and stop as before.
- The app, its documentation and its log say "app" instead of "add-on", as Home Assistant does since 2026.2.
- Code and styles nothing used any more are removed.
- The README's links work inside Home Assistant.

## 0.3.14

**After updating:** nothing to do.

- **Running, idle or off by power:** a miner is *running* (mining) from 30 W with its switch on; any power below that, or with its switch off, is *idle* (powered, not mining; a stopped NerdQAxe reports 0.06 W); only 0 W is *off*.

## 0.3.13

**After updating:** nothing to do.

- **A miner whose switch is off no longer shows as running** while its power sensor still reports the old draw (sensors can lag a few minutes); it counts as stopped at once.
- **Idle:** a miner that is switched off but still draws power (5 W or more, like a NerdQAxe at about 18 W) shows as *idle* with that draw, instead of *off* with 0 W. Idle is not counted as running, and no draw is learned from it.

## 0.3.12

**After updating:** `miners` is now a list, one entry per miner, and the old `name` / `power_w` / `entity` block no longer fits. Replace it on the Configuration tab with your miners, each with its switch and power sensor (see the documentation, *Miners*), and remove any automation that switched them with the Solar surplus sensor: the app does that now.

- **The app switches the miners itself**, one by one through their Home Assistant switches. The next miner starts while the surplus signal is on and the estimated surplus covers its draw; the one that started last stops once the house imports from the grid or drains the battery for the debounce time, then the next. At most one switch per debounce period, and a stopped miner stays off at least five minutes.
- **Each miner on the dashboard**: running or not, its power, today's hours and energy, and a switch for *auto* (the app switches it) or *manual* (left alone, with Start and Stop by hand). The panel says what the app is doing or waiting for.
- **The rated power is optional** with a power sensor: the app learns each miner's draw while it runs.
- **Stats per miner**: hours and energy of each miner per period and per day, next to the totals.
- **MQTT:** a power sensor and a *running* binary sensor per miner, besides the totals. The `miners_started` / `miners_stopped` events name the miner; new `miner_switch_failed` event.

## 0.3.11

**After updating:** nothing to do.

- **The top bar fits a phone:** the app's name and buttons on top with the theme button last, the menu full width below. When the menu doesn't fit it scrolls sideways instead of losing a tab; on a laptop it gives way the same way and the clock goes first (below 860 px).

## 0.3.10

**After updating:** nothing to do.

- Unused code removed; nothing changes in how the app works.

## 0.3.9

**After updating:** nothing to do.

- The top bar is as high as Home Assistant's own header next to it (the sidebar's "Home Assistant" bar), so the two line up. It follows Home Assistant's header height, 56 px by default.

## 0.3.8

**After updating:** nothing to do.

- A **Danger zone** at the bottom of Settings → Data deletes everything recorded: days, snapshots, events and forecast comparisons. You have to type DELETE to confirm. Your options and the inverter are not touched, and recording starts again from now. The **Database backup** button above it takes a copy first.

## 0.3.7

**After updating:** nothing to do.

- **No DoD write after a restart.** After every restart (an update, say) auto-hold wrote the DoD again although the inverter already had it. It now compares with the inverter's settings first and only writes when they differ, to spare the inverter's flash.
- **A DoD write that gets no answer is retried at once.** The inverter's Wi-Fi module drops an answer now and then. Auto-hold used to report *inverter_write_failed* and wait for its next check five minutes later. It now waits ten seconds, reads the DoD back (the command often arrived anyway) and sends it again if needed, up to three times. *inverter_write_failed* now only appears when all three attempts fail, and the next check (five minutes) tries again.

## 0.3.6

**After updating:** nothing to do. Home Assistant gets about forty new diagnostic entities, fifteen of them disabled until you switch them on on the inverter's device.

- **Everything the inverter reports is shown.** A new *Inverter readings* panel on the Settings page shows, live, all the values that were only in Debug: PV1 and PV2 voltage, current and mode, grid current, power factor and status, the backup (EPS) output, the inverter's own output and counters, the battery's status, BMS limits, warnings and errors, and the diagnosis.
- **All inverter settings are shown.** *Inverter settings* adds the four Eco schedule slots in plain text (so you can see what an Eco mode would follow), fast charging, off-grid charge, battery activation and BMS protocol, the power factor setting, shadow scan and the grid quality check.
- **The same values as MQTT sensors** (diagnostic), the eco schedules and the settings included. The modes, Eco schedules, backup output and backup supply are added disabled: switch them on in Home Assistant if you want them.
- Rows that don't apply in the current mode are greyed out: the Eco schedules outside Eco mode, the off-grid charge settings outside Off-grid mode, fast charging while it is off, and the backup output while nothing draws from it.

## 0.3.5

**After updating:** nothing to do. Auto-hold switches on, also if you had switched it off; switch it off again under *Settings → Battery control* if you don't want it. At start the app recalculates the last two weeks from its snapshots, so the solar history and the forecast accuracy change. In Home Assistant *PV today* jumps to the corrected figure once, up or down.

- **Auto-hold is on by default.** The solar forecast is what controls the battery, but auto-hold was off until switched on, so nothing happened. It now holds the battery while solar is expected and releases it when production drops off.
- **Auto-hold puts the inverter back in General mode.** It used to pause and only warn when the inverter was in another mode (Eco, say). With auto-hold on, the app now switches it back to General (at most once an hour) and carries on. With auto-hold off it leaves the mode alone.
- **Checked every hour instead of once a day.** The app reads the inverter's settings every hour, so a work mode or DoD changed elsewhere (SolarGo, the GoodWe cloud) is put right within the hour. That is one read per hour, no extra writes.
- **Solar today was wrong on ES inverters.** The inverter's "today's PV generation" counter left out solar that went straight into the battery and kept climbing on battery power after dark. Solar is now calculated from the measured power, like the other energies. That corrects the dashboard, % of forecast, the forecast accuracy and its bias, Stats and the *PV today* sensor. It updates every five minutes.
- **Yesterday's totals could carry into the new day.** Polls just after midnight stored yesterday's home, grid and battery energies under the new day, and they stuck until the real figure passed them. Fixed, and past days are corrected by the recalculation.

## 0.3.4

**After updating:** nothing to do.

- After two weeks of use, a small card in the corner of the dashboard asks for a donation. It never blocks the dashboard, which keeps running and stays usable. Maybe later asks again after 30, then 60, then every 90 days. Don't show again, or following a donate link, ends it for good.
- The README and the dashboard's status bar say that this is an unofficial app.

## 0.3.3

**After updating:** nothing to do. The first hours after the update the add-on averages the snapshots older than 14 days per minute, a few days at a time.

- **Everything is kept for good.** The 20-second snapshots used to be deleted after 14 days and the events after a year. Now nothing is deleted: snapshots older than 14 days are averaged per minute (the energies stay exact, at about a third of the size: roughly 150–200 MB a year), so every recorded day keeps its day chart and Sankey in Stats. Events are kept too.

## 0.3.2

**After updating:** nothing to do.

- The dashboard's *Live power* line chart is replaced by **Energy flow today**: a thin Sankey of where today's energy came from and went (on a phone with just the names; the values are in the tooltips). The day Sankey on Stats is unchanged.

## 0.3.1

**After updating:** nothing to do.

- New icon: a sun in the middle of a ring for the battery level, centred, in the same style as the other apps. The logo now says GoodWe.

## 0.3.0

**After updating:** nothing to do. To follow your miners, set `miners.power_w` (and optionally `miners.entity`) on the Configuration tab.

- **Miners.** The loads you switch on with the solar surplus signal (bitcoin miners) get a status: running or off, since when and what they draw, on the dashboard (a tile and in Control), as a dashed line in the live and day charts, and as hours and energy per day in Stats (tiles, the surplus chart, the day detail, a record). New configuration `miners`: `name`, `power_w` (their total rated power) and an optional `entity` (a switch or a power sensor; without it they follow the surplus signal). In Home Assistant: *Miners running*, *Miners power*, *Miners today* and *Miners energy today*, and the events `miners_started` / `miners_stopped`.
- The dashboard no longer says "DoD not read yet" (and "Work mode: not read yet") for half an hour when the first settings read fails: the controller tries again every 5 minutes until a read succeeds, the dashboard says the read failed and shows the error, and the log has it as a warning.

## 0.2.1

**After updating:** nothing to do. The sidebar entry, the dashboard and the Home Assistant device keep working; only the name changes.

- Renamed from GoodWe Monitor to **GoodWe** (the app's slug, image and data stay the same, so nothing needs reinstalling).
- The README says why it exists: an ES inverter without a proper zero-export mode, and a summer of using every bit of surplus solar at home.

## 0.2.0

**After updating:** nothing to do. If the charge cap was braking charging, it is released once at start. In Home Assistant the *Charge cap braking* entity disappears, and the *Work mode* sensor now shows the inverter's work mode (General, Backup, …) instead of its energy mode (that moved to the new *Energy mode* sensor).

Cleaner, and focused on what works on the ES: hold the battery for the evening by forecast, keep export at zero, and signal the solar surplus once the battery is full.

- **Three pages instead of five.** The **Dashboard** is everything live, solar and battery together: the energy flow, the battery (state of charge, power, temperature, health, BMS limits, cycles), the solar panels and strings against the forecast, what the controller is doing, live power and today's charts. **Stats** has all history, now including the solar forecast, its accuracy and the yields. **Settings** has the battery control and the configuration.
- **New energy flow diagram.** The live power is split over the paths it really takes (solar → home, solar → battery, grid → home, …) with the same model as the daily energies, so you see where the solar goes. Line width and speed follow the power; it shows the curtailed solar under zero export and the surplus signal.
- **The daily Sankey** is larger, horizontal with gradient ribbons, and part of the Stats day detail (same date as the day chart).
- **Work mode guard.** The controller reads the inverter's settings at start and once a day. Auto-hold only works in General mode; in any other mode it pauses, the new binary sensor *Work mode not General* turns on and a `work_mode_not_general` event is raised. Settings has a *Back to General* button instead of the four work-mode buttons (Backup does not hold the battery on the ES and Eco's schedule writes do not stick).
- **New statistics**, per day and period and as Home Assistant sensors: hours the solar-surplus signal was on and the solar used meanwhile (your miners), the solar curtailed under zero export (estimate), battery cycles (from the inverter's commissioned capacity), and battery charged and discharged in total (the ES does not count these itself, so *all time* read 0 before).
- **Removed:** the charge cap (with zero export it only curtailed solar, and LFP batteries take a full charge in their stride), the separate *while held* DoD (a hold is always DoD 0), the manual export-limit and switch controls (Zero export keeps them right; the Debug section can still send any dedicated command), and the work-mode-changed events that were really energy-mode changes.

## 0.1.2

**After updating:** nothing to do. The forecast option `planes` is now called `panels`; an existing `planes` entry keeps working, but rename it when you next edit the configuration.

- The forecast's roof entries are called **panels** in the configuration (one entry per roof side), and the dashboard and documentation say so too.

## 0.1.1

**After updating:** nothing to do.

- Gentler on the inverter's network module: every request is spaced two seconds from the previous one and five seconds from a write, reconnect attempts back off up to two minutes while the Wi-Fi is down, and opening the Battery page no longer reads the settings from the inverter by itself.

## 0.1.0

First release.

- **Dashboard** with the live energy flow (solar, grid, home, battery with state of charge), the modes the inverter and the controller are in, inverter details, today's and all-time energies, the last two hours of power and the day's energy flow as a Sankey diagram.
- **Solar**: production and forecast for today, PV strings, the next days' forecast, forecast accuracy, yields per month and per year.
- **Battery**: state of charge and health, cell and BMS details, and the battery control: Hold / Normal, the forecast-driven auto-hold with a threshold, a forecast offset and a release level, the charge cap, zero export, and the solar-surplus signal.
- **Stats**: energies per day, week or month over a chosen period, grid and battery throughput, self-sufficiency and self-consumption, a day detail with the battery's state over the day, and records.
- **Settings**: inverter details, the work mode and export limit, the forecast and MQTT configuration in use, data exports, an event log and a debug section with the raw inverter data and settings.
- **MQTT discovery**: the inverter appears in Home Assistant as a device with sensors, binary sensors (among them *Solar surplus*) and an *Events* entity for automations.
- All inverter writes use the dedicated commands that actually stick on ES/EM/BP inverters: the work mode, the on-grid depth of discharge, the grid export limit and its switch, and the battery charge current.
