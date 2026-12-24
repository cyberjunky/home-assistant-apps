# Changelog

## 0.6.3

**After updating:** nothing to do.

- **"Hot water off" while the hot water was running:** in Away and Sleep the Toon can report hot water as not enabled, while the boiler still makes it. The Dashboard took that as "off". Both heating views and the Thermostat block now always show the hot water temperature that is set.
- The *Hot water enabled* sensor in Home Assistant still passes on what the Toon reports. The documentation explains it.

## 0.6.2

**After updating:** nothing to do. A test that is already running goes on.

- **Several changes in one test:** tick one change or more. You get one measured result for all of them together, because one gas meter can't tell them apart. Next to it is what the app calculated beforehand for each change.
- **A running test shows in the advice:** what you are testing is marked, with a button to the test. The other **Test this** buttons are away until it ends, because only one test can run at a time.
- **Your house:** the line in "Gas against the outside temperature" could be drawn too high, above most of the dots. The numbers were right.
- Screenshots of the Optimizer in the README.

## 0.6.1

**After updating:** nothing to do. The savings in the Optimizer change, most of them upwards.

- **Savings in the Optimizer were too low:** the advice about Comfort, Sleep and the nights left out that a house stays cooler for hours after a lower temperature, and that sun, people and appliances heat it too. The app now fits a small heat model of your house to your own measurements, and runs your schedule and the changed one in the same weather. The difference is the saving.
- **On a cold day** and **Gas for each degree** count the free heat too.
- Advice about temperatures and times needs at least five days in a row without gaps in the measurements. The page says so when they aren't there yet.

## 0.6.0

**After updating:** nothing to do. For all advice, set `outside_temperature` to a sensor in Home Assistant, and your gas price under `prices` to see the savings in euro.

- **New: Optimizer.** A page that looks at your own measurements of the last four weeks and says what you could change. It only gives advice: it changes nothing on the Toon or the boiler.
- **Advice:** what a change would save, in m³ and in euro. Advice appears when your measurements call for it and goes away when there is nothing left to gain. It looks at Sleep and Comfort, the boiler's heating water, the night temperature, nights the heating stayed on, tap water kept hot and heating in mild weather. Next to it is what was checked: return temperature, short burns, water pressure and more.
- **Your house:** gas against the outside temperature, how the room cools in the evening, what a cold day takes, and whether heating water of 50 °C is enough for a heat pump.
- **Tests:** change one thing, and see after about three weeks whether it really helped, for the same weather.
- **Delete all recorded data** on the Info page deletes the tests too.

## 0.5.17

**After updating:** nothing to do.

- **Finds the MQTT broker later too:** the app asked Home Assistant for the broker only when it started. Was the broker not running yet, for example after a restart of the whole machine, or did its login change afterwards, then the app stayed disconnected from MQTT until you restarted it. It now keeps looking, every 30 seconds.

## 0.5.16

**After updating:** nothing to do.

- **"Running on" only when the heating has stopped:** just before the flame comes on the pump already runs, and Simple and Scene could call that "running on" for a few seconds. They now say "Heating · flame off". Right after the heating stops they no longer say "heating" for a moment either.

## 0.5.15

**After updating:** nothing to do. An automation on **Heating water circulating** sees it turn off a minute later than before.

- **The pump runs on:** when the heating stops, the app no longer says "pump off" right away. The water keeps going round for about a minute, so Simple and Scene keep it moving and say "running on". The minute was measured on one boiler; yours may differ.
- **Gas meter in the scene:** with the flame out it says "last 5 min", because the meter still shows that average.

## 0.5.14

**After updating:** burner time and burner starts can be lower than before, also for past days: the pauses between two burns no longer count as burning.

- **Pump and flame:** the Toon says "heating" for as long as the boiler is in heating mode, also while the flame is off. The app now reads the boiler's own status flags, so it shows a flame only when there is one, and whether the heating water is still going round.
- **In Simple and Scene:** a pump in the return line, and water that keeps moving between two burns.
- **New graph:** when the pump and the flame were on, for the last 24 hours on the dashboard and per day in the day detail, also for days already recorded.
- **New in Home Assistant:** the binary sensors **Flame** and **Heating water circulating**. OpenTherm has no measured pump status: the second one means the boiler is in heating mode and not making hot water.
- **Today's charts** in the day detail end at the current time instead of midnight.

A boiler that doesn't report its status flags shows no pump, and works as before.

## 0.5.13

**After updating:** nothing to do. The dashboard looks the same until you choose **Scene** above the heating system.

- **The heating system as a scene:** a **Simple / Scene** switch above the heating system. Scene draws the house with its gas meter, boiler, radiator, tap, thermostat and water pressure gauge, and the outside temperature if you have a sensor set up. Dashes and arrows move along the pipes while the burner is on: faster at a higher modulation. Your browser remembers the choice.

## 0.5.12

**After updating:** an automation that compares **Program state** or **Active preset** to a number needs the name now (see below).

- **No more errors in the Home Assistant log** for sensors that have no value yet, or a value the Toon never sends: they show as unknown.
- **Program state and Active preset by name:** `off`, `week_program`, `temporary_change`; `manual`, `comfort`, `home`, `sleep`, `away`, `holiday`, instead of numbers.
- **Counters and codes as whole numbers:** `769` instead of `769.0`.
- **Device classes** for Boiler module connected and Meter adapter connected (connectivity) and OpenTherm error (problem).
- **No more "Toon Toon"** in sensor names. Existing entity IDs stay as they are.
- **Toon 2:** bus threads and open files are found, a new WiFi RSSI sensor in dBm, and the air sensors as Humidity, eCO2 (an estimate from the VOC sensor) and TVOC. A Toon 1 keeps its WiFi signal in %.

Thanks @darkrain-nl (#302).

## 0.5.11

**After updating:** reload the Toon page once.

- **Calmer preset cards on the Program page:** plain tiles like the ones on the Dashboard, with a small colour square for the preset and square − and + buttons. The running preset has a blue border and "now"; a changed one that isn't saved yet keeps its dashed border.
- **The Toon's model** (Toon 1 or Toon 2) shows on its Home Assistant device and on the Info page, and a Toon 2 no longer gets a WiFi signal sensor that never has a value. Thanks @darkrain-nl (#300).

## 0.5.10

**After updating:** nothing to do.

- **Read only:** with `read_only: true` the Thermostat entity now shows up in Home Assistant. Its discovery message was refused because it had the presets without their command topic. Thanks @darkrain-nl (#291).
- **Two Toon apps on one Toon** (for example a second Home Assistant for testing) no longer take each other's replies. Every install introduced itself on the bus under the same name, so one of them kept losing the connection. Thanks @darkrain-nl (#292).

## 0.5.9

**After updating:** nothing to do.

- **Softer colours on the Program page:** the week program bars, the chosen preset and the "now" badge use pastel tints of the preset colours, like the bands in the charts, instead of solid red, orange, blue and green. The start of each switch time keeps a thin line in the full colour.

## 0.5.8

**After updating:** nothing to do.

- **No more pause on every page:** 30 seconds after the app started, and then once an hour, every page stopped answering for seconds (up to a minute with a large history) while the app tidied its database. It went over all samples of the last 90 days each time; now it only handles the hour that is about to be removed, which takes a fraction of a second. Your history stays as it is.

## 0.5.7

**After updating:** nothing to do.

- **Program page: presets and week program from the app.** A new Program tab shows the Comfort, Home, Sleep and Away temperatures and the week program as coloured bars, Monday to Sunday, with a line at the current time. You can change the preset temperatures, and per day the switch times and the preset from then on; add or remove a switch time and copy a day to other days. The app stores them on the Toon the way its own screen does, with the same limits (at most 6 switch times a day, in 10-minute steps, at least 30 minutes apart, temperatures in half degrees from 6 to 30 °C), and reads them back to check the Toon kept them. A holiday set on the Toon is left alone. With `read_only: true` the page only shows them.

## 0.5.6

**After updating:** nothing to do.

- **The page stays where you scrolled:** after you pressed a thermostat button (a preset, + or −, the program), every refresh of the dashboard, each 5 seconds, scrolled the page back to that button.
- **MQTT names like the other apps:** the app connects to the broker as `toon-<base topic>` instead of `app-toon-<base topic>`, and Home Assistant shows the entities as coming from "Toon" instead of "Toon app". Entities and their history stay as they are.

## 0.5.5

**After updating:** nothing to do.

- **No Supervisor API access:** the app no longer asks for access to the Supervisor API; it never needed it.
- **Start-up in the current s6-overlay layout:** the app's services are defined the way Home Assistant's base images expect now. They start and stop as before.
- The app, its documentation and its log say "app" instead of "add-on", as Home Assistant does since 2026.2.
- Code and styles nothing used any more are removed.
- The README's links work inside Home Assistant.

## 0.5.4

**After updating:** nothing to do.

- **The top bar fits a phone:** the app's name and buttons on top with the theme button last, the menu full width below. When the menu doesn't fit it scrolls sideways instead of losing a tab; on a laptop it gives way the same way and the clock goes first (below 860 px).

## 0.5.3

**After updating:** nothing to do.

- **Connection errors in plain words.** "[Errno 113] Connect call failed ('192.168.2.106', 22)" now reads "nothing answers at 192.168.2.106. Check that the Toon is on and connected to Wi-Fi, and that this is still its address". A refused connection, a timeout, an address that can't be found and a connection the Toon closed each say what happened and what to check. The original error is in the app's log at debug level. Outages from before keep their old text.

## 0.5.2

**After updating:** nothing to do.

- The Settings page is now called **Info**, like in the other apps.

## 0.5.1

**After updating:** nothing to do.

- The top bar is as high as Home Assistant's own header next to it (the sidebar's "Home Assistant" bar), so the two line up. It follows Home Assistant's header height, 56 px by default.

## 0.5.0

**After updating:** nothing to do. For costs, add your prices under the new option `prices`: see Prices in the documentation.

- **Stats is now two pages:** **Electricity** and **Gas & heating**. They share the chosen period. Each has its own tiles, day timeline, records and table of values.
- **Costs:** with your contract prices in `prices`, both pages show the costs per day, week, month or year, with fixed costs included. Returned electricity is deducted. The Dashboard shows the costs of today. Each price entry applies from its start date, so the past keeps its own prices.
- **Trends:** when electricity is used per weekday and hour, and the low tariff's share of what came from the grid.

## 0.4.11

**After updating:** nothing to do.

- Removed the one-time correction of the stored gas flow from 0.4.10, now that it has run. A database backup from before 0.4.10 keeps its gas flow 12 times too low if you restore it.

## 0.4.10

**After updating:** nothing to do. The app corrects the gas flow it stored before, once, when it starts.

- **Gas flow was shown 12 times too low.** The Toon gives the litres of the gas meter's last 5-minute step, not litres per hour. Checked on a Toon: 52 and 71 in its gas flow went with steps of 52 and 71 litres on the meter. The Dashboard, the day timeline, the Stats table and the **Gas flow** sensor in Home Assistant now show m³ per hour. Home Assistant's own history of that sensor from before the update stays as it was.

## 0.4.9

**After updating:** nothing to do.

- **Gas per hour** and **Gas flow** on the day timeline also cover a gap in the live readings, from the gas meter's 5-minute history that the app fills in after an outage. Before, a day with some live readings showed nothing for the hours in between.

## 0.4.8

**After updating:** nothing to do. On its first connect the app fills the gaps it can by itself.

- Gaps are filled from the Toon's own history after every connect, also when the app was restarted during an outage. Before, a restart (for example by an update) cut the outage short, and only the part after the restart was filled.
- **Fetch missing history** button under Settings → Connection history, which does the same on request. It only reads from the Toon.

## 0.4.7

**After updating:** nothing to do.

- A **Thermostat** climate entity in Home Assistant, through MQTT: target temperature, the presets Comfort, Home, Sleep and Away, and the modes Auto (week program) and Heat (program off). It uses the same commands as the Dashboard's controls, so you can remove the toon_climate integration. With `read_only: true` it only shows the state.
- The thermostat's setpoint control on the Dashboard is labelled **Setpoint**, and the room temperature under it reads "room now …". The old line "setpoint · room 18.9 °C" made the room temperature look like the setpoint.

## 0.4.6

**After updating:** nothing to do. Codes are recorded from this version on.

- A boiler fault gets a red **Boiler fault** banner at the top of the Dashboard, with the code the Toon's own screen shows, the boiler's own (OEM) code and the water pressure.
- The Dashboard's Boiler block shows both codes all the time.
- Stats has a **Boiler faults** log for the chosen period: when each fault started, how long it lasted, its codes and the lowest water pressure meanwhile.
- New diagnostic sensor **Boiler error code** in Home Assistant: the number the Toon shows with a fault ("Errorcode" or "ketelstoring"). The app now records it too.

## 0.4.5

**After updating:** nothing to do.

- A **Danger zone** at the bottom of Settings → Data deletes everything recorded: all values, the hourly history, the connection outages and the history of your external sensors. You have to type DELETE to confirm. Your options are not touched. The app fetches the Toon's own history again and records from now. It refuses while that history import is running. The **Database backup** button above it takes a copy first.

## 0.4.4

**After updating:** nothing to do.

- The thermostat controls respond right away. Your choice shows immediately and the controls stay usable while it's sent. It no longer waits for every value on the Toon to be read again. If the Toon refuses a change, the display goes back and says why.

## 0.4.3

**After updating:** nothing to do. The app fetches the two new histories from your Toon by itself.

- Burner hours go back about 30 days, from the boiler's real hour counter in the Toon's history.
- The day timeline's Gas flow chart also works for about the week before the update, from the gas meter's 5-minute history in the Toon.

## 0.4.2

**After updating:** nothing to do.

- The day timeline on the Stats page shows gas per hour, also for days from before the app was installed, as far back as the Toon keeps hourly values (about five years). The Gas flow chart only appears on days that have readings, because the Toon keeps no history of it.
- New option `boiler_name`: the name of your boiler, shown on the Dashboard and in Settings.
- **Burner hours** on the Stats page shows the boiler's own hour counter again, with the date it starts from. 0.4.0 used the Toon's history of burner minutes, which is far too low to be real burner time (637 hours where the gas used would take at least 2,270). The number starts small, but it's true.

## 0.4.1

**After updating:** nothing to do.

- The flame in the heating diagram's boiler grows with the modulation, from small at low power to big at full power, and flickers while the burner is on.

## 0.4.0

**After updating:** nothing to do. The Dashboard can now change your thermostat; set the new option `read_only` to turn that off.

- Control the thermostat from the Dashboard: raise or lower the setpoint, choose a preset, and turn the week program on or off.
- The change goes to the Toon right away and the Dashboard shows the result. If it doesn't go through, you see why.
- The Stats tiles also show what the total comes to per day, week, month or year, following your **Per** choice.
- **Burner hours** on the Stats page now includes the Toon's own history, where it has burner minutes. It only counted from when the app started logging.
- **Condensing** says since when it has data. It and the heat estimate rest on return temperatures, which are only recorded from version 0.2.0 on.

## 0.3.0

**After updating:** nothing to do. New options are optional. The app now asks for access to Home Assistant's API, which it uses only to read the sensors you name.

- The heating diagram has the same design as GoodWe's energy flow, with moving dots along the pipes in use.
- A water pressure chart of the last 30 days on the Dashboard.
- Settings shows what's in the database and has a **Database backup** download.
- Stats shows the energy in the gas you used, and an estimate of the heat it gave. That estimate assumes a typical condensing boiler at your return temperature: measuring the real heat needs a flow meter.
- New options: `external_sensors`, a list of Home Assistant sensors with a name and an entity, and `outside_temperature`. They get a tile on the Dashboard and appear in the charts: outside with the room, other temperatures with the boiler, other units in a chart of their own. Every reading is stored like the Toon's own values, and they are in the Stats table and the CSV exports.
- New option: `gas_kwh_per_m3`, the energy in your gas.

## 0.2.1

**After updating:** if you still see the old single page, reload it once in a private window or clear the browser's cache for Home Assistant.

- The browser no longer keeps an old copy of the dashboard page after an update. A cached page could keep showing the old single page, with fresh values, after updating to 0.2.0.

## 0.2.0

A real dashboard. Still only reads.

- New **Dashboard**: the heating system at a glance, thermostat and boiler state, the next program change, today's use and 24-hour charts.
- New **Stats**: smart meter, heating and boiler over any period, with burner starts, short runs, temperatures while heating, modulation, pressure trend, night base load, gas per weekday and hour, records, a day timeline and CSV export.
- New **Settings**: the Toon's health, connection history and configuration.
- Imports the Toon's burner minutes and boiler operating mode too, also on existing installs. The operating mode is only stored for now, because what its values mean isn't known yet.
- Records the burner's state over time, which burner statistics are based on.
- Removed the import of a thermostat year file that doesn't exist; the Toon keeps thermostat values for 30 days.

## 0.1.2

**After updating:** nothing to do.

- The README and the dashboard's footer say that this is an unofficial app.

## 0.1.1

**After updating:** nothing to do.

- After two weeks of use, a small card in the corner of the dashboard asks for a donation. It never blocks the dashboard, which keeps running and stays usable. Maybe later asks again after 30, then 60, then every 90 days. Don't show again, or following a donate link, ends it for good.

## 0.1.0

First version. Reads only.

- Boiler, heating, energy and health values from the Toon's message bus, over one SSH connection that reconnects by itself.
- Local database with every sample for 90 days and hourly values for good.
- Import of the Toon's own history, and filling in the gap after an outage.
- Connection history that tells a restart of the Toon from a lost connection.
- Dashboard through ingress and MQTT discovery for Home Assistant.
