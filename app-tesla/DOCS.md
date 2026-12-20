# Home Assistant App: Tesla

This app records every trip and charging session of your Tesla and shows them on a live
map, with statistics on distance, energy, consumption, charging and battery health. It
runs entirely on your Home Assistant, served through ingress, and stores everything in its
own data folder.

After installing and starting the app, open **Tesla** from the sidebar and sign in to
Tesla (next section). Logging starts as soon as your cars appear.

## Signing in to Tesla

Tesla has no way for third-party tools to log in by themselves, and its sign-in ends in an
app link that an ordinary browser can't open. This app therefore brings its own browser:

1. Open the dashboard and click **Sign in** (or **Settings → Sign in with Tesla**).
2. Tesla's own sign-in page appears in the dialog. It runs in a browser inside the app;
   you see its screen and it gets your mouse and keyboard. Click in it and sign in as
   usual, including your verification code or captcha if Tesla asks for one.
3. That's it. When Tesla accepts the sign-in the dialog closes, your cars appear within
   seconds and logging starts.

You only do this again if you change your Tesla password or sign out. The sign-in browser
only runs while the dialog is open (it needs about 300 MB of memory for that minute) and
starts empty each time.

**With a refresh token instead.** If you'd rather not type your password into a browser
running in the app, or the built-in browser doesn't work for you, pick **With a refresh
token** in the dialog. [Tesla Auth](https://github.com/adriankumpf/tesla_auth) is a small,
free and open-source program for Windows, macOS and Linux that shows Tesla's sign-in in a
window on your own computer and hands you the tokens. Paste its refresh token (or
everything it shows) into the dialog and this app connects.

## Importing existing history

Already have history in another logger that uses a PostgreSQL database? **Settings → Data
→ Import history** reads your drives, positions, charging sessions, states and software
versions straight from it and adds them, matching cars by VIN. Enter the database host,
name, user and password (from that app's configuration). The values are stored in
metric km, so they carry over directly. It only reads; nothing in the source changes, and
running it again never duplicates, and it fills in what trips and sessions already here are
missing, such as tire pressures. Trips imported this way keep their GPS track; home charging
and Supercharging both come across. Parked positions, cables, chargers and climate settings
come along too; TeslaMate's sleep timing and geofence prices do not. Every car in that
database comes along. One that isn't on your Tesla account any more, such as a loan car, shows
as such under **Settings → Vehicles**, with a **Remove car** button.

## How it works

```
Tesla account ──▶ owner API ──▶ vehicle monitor ──▶ SQLite ──▶ dashboard (ingress)
                  streaming ──▶      │                    └──▶ statistics
                                     └──▶ MQTT discovery ──▶ Home Assistant entities
```

- **Signing in.** Tesla's sign-on service hands a plain HTTP client (any library) access
  tokens that only its Fleet API accepts, so the owner API would refuse them with a 403.
  This app therefore requests the tokens through its own browser — the real Chromium
  that shows you the sign-in page — whose requests Tesla accepts. The owner API calls
  themselves are made by the app directly, since the API accepts any valid token. Token
  renewals briefly start that browser again.
- **Reading the car.** While the car is awake its data is read on these intervals (all
  adjustable under `polling`):

  | When | How often it reads the car |
  |------|-----------|
  | Driving | every **3 s** (and Tesla's live stream adds ~1 position per second; the stream never makes it read more often than this) |
  | Charging | every **10 s** |
  | Online & idle | every **15 s** |
  | Asleep / offline | a lightweight online-or-asleep check every **30 s** (this one doesn't wake the car) |

  Separately, the **charging history** (billed Supercharger costs) is checked about every
  5 minutes, but only actually calls Tesla when a fast-charge is waiting for its bill, on
  the first start, or when you press Fetch. Home Assistant **zones** are refreshed hourly,
  and an **address** is looked up once per place and then cached.

  Two things are read along with an awake car's data, never by themselves, so they don't
  keep the car awake: Tesla's **chargers nearby** (at most every 15 minutes, or every 5
  minutes once the car has moved 3 km) and whether **mobile access** is on (every 6 hours).
  When Tesla refuses or fails one of them, it is tried again an hour later.
- **More than one car.** Every vehicle on the account is followed separately. When there's
  more than one, a car selector appears in the top bar; the dashboard, trips, charging and
  stats all show the selected car, and each car becomes its own device over MQTT.
- **Letting it sleep.** Reading a car's data keeps it awake, which costs range. After 15
  minutes without activity (no driving, charging, climate, sentry mode, open doors or
  software update) this app stops reading the data and only checks whether the car is
  online, which doesn't keep it awake. If it is still awake after 20 minutes its data is
  read once and the wait starts again. An asleep car is never woken up, unless you press
  **Wake up** on the dashboard.
- **Live stream.** Tesla's streaming channel delivers position, speed, power and elevation
  about once a second while driving, and reports activity while the car is being left
  alone, so a drive that starts in that window is caught right away. With `streaming` off,
  trips are still recorded (a position every few seconds), but without elevation, and a
  drive or charge that starts while the car is being left alone is only noticed when that
  window ends.
- **Trips and charges.** A trip starts when the car is put in gear and ends when it is
  parked; a charging session starts when power flows and ends when it stops. Trips shorter
  than 50 m and sessions that added nothing are dropped. A trip survives a tunnel or an
  app restart of up to five minutes. Charging that stops and starts again within six hours
  while the car stays plugged in at the same place (a paused charge, a full home battery)
  continues the same session; after a longer pause it is a session of its own, counting
  only what was added after the pause.
- **Energy.** The car doesn't report the energy a trip used, only its rated range.
  This app converts range to kWh with the car's rated consumption (Wh per km of range),
  which it learns from your charging sessions (energy added ÷ range gained, median of the
  last 25; both counted from the moment the car's energy counter starts, which lags behind
  the range). Until the first decent session a typical value for the model is used. Each trip
  keeps the value of its own time (learned from the charges before it), so when the car's
  rated consumption changes (other wheels, a software update) only the trips from then on
  follow; trips from before the first few charges are recalculated once those come in.
  `efficiency_wh_km` fixes one value for all trips instead.
- **Battery health.** Every charge that raises the battery level by at least 20 points
  measures the usable capacity: kWh added ÷ battery % gained. Stats → Battery health follows
  that over time and compares it with the capacity when new: `battery_capacity_kwh` if you
  set it, else the best the app measured. Because it goes by the battery level and not by
  the rated range, new wheels or a software update don't look like wear. A car with only
  imported sessions that lack a power curve falls back to the rated range at 100%.
- **Charges the app didn't see.** When the car comes back (after being offline, or after
  the app wasn't running) with at least 5% more battery than it was last seen with, and no
  recorded charge covers that time, the app adds an **estimated** charge: the battery % gained
  × the capacity measured. It is marked "est." on the Charging page. Without a power curve
  it has no duration, energy from the charger or cost. If it turns out to be a session in
  Tesla's charging history (a Supercharger), that session replaces it.
- **Charging cost and efficiency.** The energy drawn from the charger is measured from
  voltage, current and phases (AC) or the reported power (DC), so it includes charging
  losses; efficiency is energy added ÷ energy drawn.
- **What a session cost.** The car doesn't know. For a fast-charge session this app looks
  up what Tesla billed in your account's charging history (the one the Tesla app shows) and
  uses that amount, including any idle fee; the bill usually appears within minutes to
  hours. An amount in another currency than yours is shown with the session but not counted
  in the totals. Sessions at home and at other networks get energy drawn × the price of their location's
  price tag (**Settings → Charging prices**), or else `cost_per_kwh`.
  **Set cost** on the Charging page overrides either.
- **Prices that change by the hour.** With a dynamic contract, press **Sensor** next to a
  price tag and name the Home Assistant sensor with the current price per kWh (Nord Pool,
  ENTSO-e, Tibber, Zonneplan, a template of your own). Every part of a session then costs what
  a kWh cost at that moment, by the hour or the quarter, following the session's power curve.
  - Use a sensor with the price you really pay: a bare market price lacks energy tax, VAT and
    the supplier's fee. A template sensor can add those.
  - Prices per kWh or MWh work, in whole currency or cents; so do negative prices.
  - Past sessions at the tag's locations are priced again too: with the exact prices as long as
    Home Assistant's recorder has them (10 days by default), before that with the hourly averages
    of its long-term statistics, if the sensor has those. The app keeps its own copy from then on.
  - Hours without a price use the tag's own fixed price, or else `cost_per_kwh`. With neither,
    the session's cost stays unknown.
  - A tag counts for every session at a place with the same name. Use **Set cost** for a session
    at a public charger that lies inside your home zone.

## Web Dashboard

Open it from the sidebar. It follows Home Assistant's light/dark theme (🌓 in the top bar
overrides that).

- **Dashboard** — Map with the car, the drive in progress and the last 24 hours of routes;
  battery, range and charge limit; what the car is doing right now; vehicle details; totals
  for today, 7 days and 30 days; recent activity. 📍 keeps the car in view.
  **Schedules** lists the charging and preconditioning schedules set in the car (software
  2024.26 and later). **Chargers nearby** lists Tesla's Superchargers and destination
  chargers near the car as the car's own screen does, with the free stalls of a
  Supercharger at the time shown, and a pin each on the map; click one to see it and the
  car together (the map then stops following the car).
- **Trips** — Pick a period (or one day or a span of days with **Dates…**), click a trip. The map shows the route coloured by speed; hover
  the chart (speed, power, elevation or battery) to see where on the route you were. **GPX**
  downloads the track. **CSV** downloads the trips of the period shown.
- **Charging** — Pick a period the same way, then a session to see where it was, its power curve and battery level.
  **Set cost** overrides the calculated cost, for example for a fast charger with its own
  price. A session priced by a sensor also shows the electricity price while it charged. **CSV**
  downloads the sessions of the period shown.
- **Chargers** — Public chargers in the Netherlands, free or taken, from NDW's open data
  (every Dutch operator publishes there by law: Allego, Shell, Vattenfall, TotalEnergies and
  the rest). Zoom in on the map to see them: green is free, red is taken, grey is unknown.
  Click one and press **Watch** to keep an eye on it (up to 20). Watched chargers are listed
  on the left with how many of how many points are free, checked every minute. Give each a
  name and pick when to be told: **Free and taken**, **When free**, **When taken** or
  **Off**. Under the list, pick one of Home Assistant's notify actions (for example
  `notify.mobile_app_your_phone`) and press **Send a test**. A notification replaces the
  previous one of the same charger on the phone. Every change also fires the event
  `tesla_public_charger` (with `id`, `name`, `state`, `previous`, `available`, `total`,
  `operator`, `address`, `latitude`, `longitude`) for automations of your own.
  *Operator's last update* says when the operator last reported the charger; some report
  rarely, so an old time means the state may be out of date. When NDW can't be reached the
  last known state stays, with a ⚠, and the app tries again with longer pauses (up to 15
  minutes).
- **Stats** — Pick a period and bar size, including tire pressure over time. Hover any chart for exact values; click a record
  to open that trip or session. The "Where you've been" map is built from cells of about
  100 m that each trip is mapped into when it ends, so it stays quick however much history
  there is; right after an update or an import it says "mapping N trips…" while it catches up.
  Also on Stats:
  - **Anything to check?** Four checks that always look at the last days, whatever the
    period: parking loss in the last 7 days against the last 90 (2× or more is flagged),
    charging efficiency over 30 days (below 85%), charges without a price in the last 90
    days, and days since a charge last measured the battery capacity (over 60).
  - **Range** — the real range on a full battery (capacity ÷ your consumption), the share
    of the rated range you get, and consumption by average trip speed (stops included),
    trip length and hills (net climb per km). A band needs 3 trips.
  - **Charging cost** — average price per kWh (charges with a price above zero), energy
    lost while charging and what it cost, and cost split into AC and DC. **DC chargers by real
    speed** ranks DC places (2 or more sessions) by the average power between 10% and 80%;
    the **DC charging curve** is the median power at each battery level, Tesla
    Superchargers against other networks.
  - **Parking loss** — the range lost between drives and charges, over stops of 1 hour to
    30 days: per parked day, as a share of the battery, in kWh and in money (at your
    average price per kWh), per calendar day, the parks that lost the most, and split by
    how much of the time the car slept.
  - **Monthly report** (beside the period) opens one month on a page to print or save as PDF:
    distance, consumption, charging and cost next to the month before, the distance per day, the
    longest trips, where you charged and went, the odometer and the range lost while parked. A
    month still going on is compared with the same part of the month before. It names places.
  - **Battery report** (under Battery health) opens a one-page summary to print or save as
    PDF, for a buyer: health, capacity over time, how reliable the estimate is, the car and
    how the battery was used. It holds no places, trips or costs.
- **Settings** — Tesla account, vehicles, CSV and database downloads, and what the app is
  configured to do.

The dividers between list, map and details can be dragged; double-click one to reset it.

## Configuration

| Option | Default | Description |
|--------|---------|-------------|
| `units` | `metric` | `metric` (km, °C, bar) or `imperial` (mi, °F, psi). Display only: data is stored in metric, so you can switch at any time |
| `currency` | `EUR` | Three-letter currency code for charging costs |
| `cost_per_kwh` | `0` | Price per kWh for charging sessions whose location has no price tag with a price of its own; `0` leaves their cost unknown |
| `supercharger_costs` | `true` | Use what Tesla billed for sessions at its own chargers (from your account's charging history) as their cost |
| `efficiency_wh_km` | `0` | Rated consumption in Wh per km of rated range; `0` learns it from your charging sessions |
| `battery_capacity_kwh` | `0` | Usable battery capacity when new, in kWh (from the car's specifications); battery health compares with it. `0` compares with the best capacity measured |
| `streaming` | `true` | Use Tesla's live stream (see [How it works](#how-it-works)) |
| `geocoding` | `true` | Look up addresses at OpenStreetMap Nominatim |
| `log_level` | `info` | `debug`, `info`, `warning` or `error` |

### Polling

| Option | Default | Description |
|--------|---------|-------------|
| `driving_seconds` | `3` | Interval while driving (10 seconds or this value, whichever is larger, while the live stream delivers positions) |
| `charging_seconds` | `10` | Interval while charging |
| `online_seconds` | `15` | Interval while awake and doing nothing in particular |
| `asleep_seconds` | `30` | Interval of the online/asleep check while asleep or being left alone |
| `idle_minutes` | `15` | Idle time before the car is left alone to fall asleep |
| `sleep_window_minutes` | `20` | How long the car is left alone before its data is read once again |

The defaults suit most cars. A car that doesn't fall asleep usually has sentry mode on, or
needs a longer `sleep_window_minutes`.

### MQTT

With Home Assistant's Mosquitto broker app installed nothing needs to be set: the broker is
found automatically. For another broker fill in `host`, `port`, `user` and `password`.
`enabled: false` turns MQTT off.

Each car becomes a device with:

- **Sensors** — state (`online`, `driving`, `charging`, `updating`, `asleep`, `offline`),
  battery, usable battery, range, estimated range, odometer, speed, power, inside and
  outside temperature, charging state, charger power, charge energy added, charge limit,
  time to full charge, software version, tire pressures; as diagnostics also ideal range,
  set temperatures, fan, seat heaters, keep climate mode, cabin overheat protection, charger
  voltage, current, phases, type, brand and cable, offered and requested current, port latch,
  scheduled charging and sunroof
- **Binary sensors** — lock, plugged in, climate, auto climate (unknown for cars that don't
  report it), sentry mode, doors, windows, trunk,
  frunk, occupied, software update available, preconditioning, charge port door, battery
  heater, front and rear defrost, steering wheel heater, each door and window, a warning per
  tire, valet mode, speed limit mode
- **Device tracker** — the car's location, so it shows on Home Assistant's map and in zones

The car's whole state is one retained JSON message on `tesla/<VIN>/state`
(`base_topic` changes the first part), sent again only when something changes;
`tesla/status` is `online` while the app runs.

## Privacy

This app runs entirely on your Home Assistant. It has no cloud service of its own, no
analytics and no telemetry, and nothing is ever sent to its author. This is everything it
fetches, stores and sends, and why.

### What it fetches

| From | What | Why |
|------|------|-----|
| Tesla sign-on (`auth.tesla.com`) | Access token and refresh token, when you sign in and at every renewal | To read your car's data on your behalf |
| Tesla owner API (`owner-api.teslamotors.com`) | The vehicles of your account; for each car its state, position, speed, power, odometer, battery level and range, charging details and settings, temperatures, climate and heaters, lock/doors/windows, tire pressures and warnings, valet and speed limit mode, the car's display settings, software version, navigation destination, its charging and preconditioning schedules, whether mobile access is on, and Tesla's chargers near the car | The dashboard, and recording trips and charging sessions |
| Tesla streaming (`streaming.vn.teslamotors.com`) | Position, speed, power, elevation, battery level and range, about once a second while driving | Detailed trips, and noticing activity without keeping the car awake (`streaming`) |
| Tesla charging history (same API) | Your sessions at Tesla's chargers: time, location name and billed amounts | The real cost of Supercharger sessions (`supercharger_costs`) |
| Tesla's picture service (`static-assets.tesla.com`) | A picture of the car's model and paint, once per paint and wheels. The request holds no VIN or account | The picture on the dashboard |
| OpenStreetMap Nominatim | The address at a coordinate | Naming where trips and charging sessions start and end (`geocoding`) |
| NDW open data (`dotnl.ndw.nu`) | Public chargers in an area of the map: address, operator, connectors and how many are free | The Chargers page, and every minute for the chargers you watch. Only when you open that page or watch a charger |
| Home Assistant | Your zones (name, position, radius), map tiles, time zone, and the MQTT broker's address and login; the prices of a sensor you give a price tag (every 5 minutes), and the names of price sensors when you pick one | Place names such as "Home", the maps, local times, publishing entities, and the cost of charging |
| Another logger's database (only when you run the import) | Your drives, charges, positions, states, versions and the car's details, read once from the PostgreSQL database you point it at | Bringing your existing history into this app; nothing is written back |

The only thing it ever asks the car to do is **Wake up**, and only when you press that
button.

### What it stores

Everything is in the app's private storage (`/data`), which is part of Home Assistant
backups of the app.

| Where | What | Why |
|-------|------|-----|
| `tokens.json` | Tesla access token, refresh token, their expiry and your account's e-mail address | Staying signed in; the address is shown in Settings so you know which account is connected. Never your password |
| `car-images/` | The car's picture | So it is fetched only once |
| `tesla.db`: cars | VIN, name, model, trim, colour, wheels, spoiler, version name, battery type, learned consumption, last known state | Showing the car and its last values while it sleeps |
| `tesla.db`: positions | Time, position, heading, elevation, speed, power, odometer, battery level, range, temperatures, climate settings, battery heater state and tire pressures: every second or few seconds while driving, about once a minute while parked and awake | Drawing trips, the charts and the statistics |
| `tesla.db`: trips and charges | Start and end time, place and position, distance, energy, battery levels, speeds, temperatures; per charging session also the power curve, cable, charger type, offered and requested current, battery heater state, cost and what Tesla billed | The Trips, Charging and Stats pages |
| `tesla.db`: states and software versions | When the car was driving, charging, online, asleep or offline; when a software version was first seen | Time-in-state, parking loss and how much the car slept while parked, software history |
| `tesla.db`: addresses | Looked-up addresses per coordinate | So the same place is never looked up twice |
| `tesla.db`: electricity prices | The prices of the sensors your price tags name, with their times | Pricing a session by the hour, also after Home Assistant forgot the prices |
| `public_chargers.json` | The public chargers you watch (id, position, your name for it, when to notify) and the notify action | The Chargers page |

The database is never sent anywhere. You can download it, or trips and charges as CSV,
under **Settings → Data**; those downloads never contain the tokens. Uninstalling the app
removes all of it.

### What it sends

| To | What | When |
|----|------|------|
| Tesla | Your tokens with every request; your keystrokes and clicks while you sign in; the token requests, made by the app's own browser | Always; the sign-in runs in a browser inside the app, so what you type travels from your browser through Home Assistant to that browser and on to Tesla. It is not stored or logged, and that browser's cookies and cache are deleted when the dialog closes |
| OpenStreetMap Nominatim | The coordinates where a trip or charging session starts and ends, once each | Only with `geocoding` on. Places inside a Home Assistant zone are named without a lookup |
| NDW open data | The corners of the map area you look at on the Chargers page, and a small area around each watched charger, every minute | Only when you use the Chargers page; never the car's position |
| Home Assistant | A notification through the notify action you chose, and the event `tesla_public_charger` | When a watched charger turns free or taken |
| Your MQTT broker | The car's current state including its position, as one retained message | Only with MQTT on and a broker available |
| Google Fonts | A request for the IBM Plex fonts, from your browser | When the dashboard loads; without internet it falls back to system fonts |

The app's log (visible in Home Assistant) contains state changes, trip and charge summaries
without positions, and once per start a summary of your newest Tesla charging-history entry
(time, location name, amount). It never contains tokens, your password or what you type.

**Access.** The dashboard is only reachable through Home Assistant (ingress), so only
signed-in Home Assistant users can see where the car is and has been, or sign in to Tesla.
If you open Home Assistant over plain `http://`, everything between your browser and Home
Assistant, including a Tesla password typed in the sign-in dialog, is unencrypted on that
network, as with Home Assistant's own login.

## Good to know

- This app uses Tesla's owner API, the one the Tesla app uses. It is not an official
  third-party interface; Tesla can change it without notice, and an update of this app may
  then be needed.
- Tesla business (fleet) accounts that were moved to the Fleet API cannot use the owner API
  and are not supported.
- History starts when the app starts logging. Statistics such as battery health and the
  learned consumption get better after a few weeks of trips and charges.

## Requirements

- Home Assistant with Supervisor, on a 64-bit system (`amd64` or `aarch64`, e.g. a
  Raspberry Pi 4/5 running 64-bit Home Assistant OS)
- Home Assistant 2026.9 or newer: the maps load their OpenStreetMap tiles through Home
  Assistant's built-in map tile proxy
- A Tesla account with at least one car
- About 900 MB of disk space for the image (it includes the browser used for signing in)
  and about 300 MB of free memory while you sign in
- For the entities: an MQTT broker (the Mosquitto broker app) and Home Assistant's MQTT
  integration

## Development

No car needed: `tools/mock_tesla.py` is a stand-in for Tesla's servers with one simulated
car that keeps driving, charging and falling asleep, and `tools/seed_demo.py` fills a
database with a year of invented history.

```bash
pip install aiohttp "httpx[http2]" "paho-mqtt>=2.1" ruff

python3 tools/mock_tesla.py &
TESLA_DATA_DIR=/tmp/tesla python3 tools/seed_demo.py        # optional
TESLA_AUTH_HOST=http://127.0.0.1:9911 TESLA_API_HOST=http://127.0.0.1:9911 \
TESLA_WSS_HOST=ws://127.0.0.1:9911 TESLA_DATA_DIR=/tmp/tesla \
python3 -m src                                                        # http://localhost:8099
```

Sign in on the dashboard; the simulated sign-in page ends in the same kind of app link as
Tesla's. The sign-in browser needs Chromium and Xvfb on your machine; without a virtual
display, `TESLA_BROWSER_HEADLESS=1` runs it headless (fine for the simulator, refused
by the real Tesla). `./lint.sh` checks formatting and lint; `./lint.sh fix` fixes what it
can. `python3 -m pytest tests` runs the tests (`pip install pytest`); they need no car and
no network.

## Credits

- [Leaflet](https://leafletjs.com/) and [Leaflet.heat](https://github.com/Leaflet/Leaflet.heat) — Interactive maps
- [Chromium](https://www.chromium.org/) — The sign-in browser
- [Tesla Auth](https://github.com/adriankumpf/tesla_auth) — Token app for the alternative way to sign in (a separate program, not part of this app)
- [OpenStreetMap](https://www.openstreetmap.org/) — Map tiles and, through [Nominatim](https://nominatim.org/), addresses

This app is an independent project. It is not affiliated with, endorsed by or sponsored
by Tesla, Inc.; "Tesla" is a trademark of Tesla, Inc.
