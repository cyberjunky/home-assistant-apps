[![GitHub Activity][commits-shield]][commits]
[![License][license-shield]](LICENSE)
![Project Maintenance][maintenance-shield]

[![Donate via PayPal](https://img.shields.io/badge/Donate-PayPal-blue.svg?style=for-the-badge&logo=paypal)](https://www.paypal.me/cyberjunkynl/)
[![Sponsor on GitHub](https://img.shields.io/badge/Sponsor-GitHub-red.svg?style=for-the-badge&logo=github)](https://github.com/sponsors/cyberjunky)

# Cyberjunky's Home Assistant Apps

My collection of Home Assistant apps (add-ons). Each app lives in its own folder with
its documentation, changelog and security policy.

## Installation

[![Open your Home Assistant instance and show the add add-on repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fcyberjunky%2Fhome-assistant-apps)

Alternatively:

1. Go to **Settings → Apps → App Store**
2. Open the menu (⋮) and choose **Repositories**
3. Add the following URL and click **Add**:

```txt
https://github.com/cyberjunky/home-assistant-apps
```

The apps below then appear in the store under **Cyberjunky's Home Assistant Apps**.

## Apps

### <img src="app-arcade/icon.png" alt="" width="36" align="absmiddle"> [Arcade](app-arcade/)

![Version][arcade-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Classic arcade games in Home Assistant, opened from the sidebar: MAME runs in your browser,
with the original graphics and sound, keyboard, gamepad and touch controls, save states, and
high scores kept on the server. Contains no games: you add ROM files you have the right to
use, for example the free ones on mamedev.org.

[:books: Documentation](app-arcade/DOCS.md) · [:memo: Changelog](app-arcade/CHANGELOG.md) · [:lock: Security](app-arcade/SECURITY.md)

### <img src="app-bitcoin-node/icon.png" alt="" width="36" align="absmiddle"> [Bitcoin Node](app-bitcoin-node/)

![Version][bitcoin-node-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Unofficial dashboard for your own Bitcoin node, opened from the sidebar. The chain, the mempool,
fee estimates and peers from Bitcoin Core, your Lightning wallet, channels and routing from LND,
and Tor. Charts over time, a health list, the node in Home Assistant over MQTT with events for
blocks and payments, and a copy of LND's channel backup. It only reads.

[:books: Documentation](app-bitcoin-node/DOCS.md) · [:zap: Lightning guide](app-bitcoin-node/LIGHTNING.md) · [:memo: Changelog](app-bitcoin-node/CHANGELOG.md) · [:lock: Security](app-bitcoin-node/SECURITY.md)

### <img src="app-chronicle/icon.png" alt="" width="36" align="absmiddle"> [Chronicle](app-chronicle/)

![Version][chronicle-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Dashboard for the long-term history that the
[Chronicle integration](https://github.com/cyberjunky/home-assistant-chronicle) keeps in
TimescaleDB, opened from the sidebar. What is recorded and how much, every entity's history as
a chart or state timeline, chunks and compression, TimescaleDB's background jobs, and a
read-only SQL page with described examples and a history of your queries. Only reads.

[:books: Documentation](app-chronicle/DOCS.md) · [:memo: Changelog](app-chronicle/CHANGELOG.md) · [:lock: Security](app-chronicle/SECURITY.md)

### <img src="app-dashboard/icon.png" alt="" width="36" align="absmiddle"> [Dashboard](app-dashboard/)

![Version][dashboard-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Your home on a wall tablet in a calm, typographic style. Press the pencil and drag your sensors,
lights, thermostat, blinds, scenes, charts, calendars and cameras onto pages you make yourself.
Tap a reading for its history, see the door when the bell goes, and let the tablet turn dark and
dim at night. Fonts, colours and what shows at which time of day are yours to set.

[:books: Documentation](app-dashboard/DOCS.md) · [:memo: Changelog](app-dashboard/CHANGELOG.md) · [:lock: Security](app-dashboard/SECURITY.md)

### <img src="app-dishylink/icon.png" alt="" width="36" align="absmiddle"> [Dishylink](app-dishylink/)

![Version][dishylink-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Starlink dish and router dashboard with 24/7 recorded history, powered by
[Dishylink](https://github.com/DaveyHert/Dishylink). Reads the dish and router over the
local network, opens from the sidebar through ingress, follows your light/dark mode and
keeps flash writes low by recording in RAM.

[:books: Documentation](app-dishylink/DOCS.md) · [:memo: Changelog](app-dishylink/CHANGELOG.md) · [:lock: Security](app-dishylink/SECURITY.md)

### <img src="app-fireservicerota/icon.png" alt="" width="36" align="absmiddle"> [FireServiceRota](app-fireservicerota/)

![Version][fireservicerota-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Unofficial dashboard for Home Assistant's FireServiceRota (Brandweerrooster) integration,
opened from the sidebar. The incident you are called for on a live map with a countdown and
acknowledge/reject buttons, your duty, a Wallboard for an always-on screen, and the history
of every incident and response with statistics. Reads everything from Home Assistant.

[:books: Documentation](app-fireservicerota/DOCS.md) · [:memo: Changelog](app-fireservicerota/CHANGELOG.md) · [:lock: Security](app-fireservicerota/SECURITY.md)

### <img src="app-flipper/icon.png" alt="" width="36" align="absmiddle"> [Flipper](app-flipper/)

![Version][flipper-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

A workbench for a Flipper Zero on USB, opened from the sidebar. Shows the Flipper's screen and
presses its buttons, manages the files on its SD card, and builds and starts apps on it: C apps
with Flipper's own build tool, and JavaScript. Includes the Flipper's command line and log.

[:books: Documentation](app-flipper/DOCS.md) · [:memo: Changelog](app-flipper/CHANGELOG.md) · [:lock: Security](app-flipper/SECURITY.md)

### <img src="app-freqtrade/icon.png" alt="" width="36" align="absmiddle"> [Freqtrade](app-freqtrade/)

![Version][freqtrade-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Unofficial dashboard for your Freqtrade trading bots, opened from the sidebar. All bots together
on one overview, a page per bot with its trades, performance, balance and a candle chart with the
strategy's indicators and signals, and every trade as it happens over the bot's WebSocket. Each
bot appears in Home Assistant over MQTT, with an event for every trade.

[:books: Documentation](app-freqtrade/DOCS.md) · [:memo: Changelog](app-freqtrade/CHANGELOG.md) · [:lock: Security](app-freqtrade/SECURITY.md)

### <img src="app-garminconnect/icon.png" alt="" width="36" align="absmiddle"> [Garmin Connect](app-garminconnect/)

![Version][garminconnect-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Unofficial Garmin Connect history and statistics, opened from the sidebar. Fetches your whole
history and shows what the Garmin site doesn't: what goes with a good night, social jetlag,
streaks, days your body looked off, Eddington numbers and a heat map of every track. Standalone;
no cloud, no telemetry.

[:books: Documentation](app-garminconnect/DOCS.md) · [:memo: Changelog](app-garminconnect/CHANGELOG.md) · [:lock: Security](app-garminconnect/SECURITY.md)

### <img src="app-goodwe/icon.png" alt="" width="36" align="absmiddle"> [GoodWe](app-goodwe/)

![Version][goodwe-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

GoodWe inverter dashboard and battery controller, opened from the sidebar. Live energy flow,
solar, battery and grid statistics, a solar forecast that holds the battery for the evening,
zero export and a solar-surplus signal to switch loads once the battery is full, all
published to Home Assistant over MQTT.

[:books: Documentation](app-goodwe/DOCS.md) · [:memo: Changelog](app-goodwe/CHANGELOG.md) · [:lock: Security](app-goodwe/SECURITY.md)

### <img src="app-knxray/icon.png" alt="" width="36" align="absmiddle"> [KNX-Ray](app-knxray/)

![Version][knxray-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

An unofficial KNX application, not associated with the KNX Association: a read-only X-ray of a
KNX installation, opened from the sidebar. A live bus monitor, a
long-term recording with charts and statistics, and checks that hold the bus, the ETS project and
Home Assistant's KNX entities against each other and say what does not add up. Finds KNX IP
interfaces on the network and asks devices whether they are there.

[:books: Documentation](app-knxray/DOCS.md) · [:memo: Changelog](app-knxray/CHANGELOG.md) · [:lock: Security](app-knxray/SECURITY.md)

### <img src="app-lottery/icon.png" alt="" width="36" align="absmiddle"> [Lottery](app-lottery/)

![Version][lottery-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Dashboard for your Bitaxe, NerdQAxe, Lucky Miner and other AxeOS solo miners, opened from the
sidebar. Your odds of a block this block, today and this year, how close your best share
came, the prize and the cost of a ticket, and a page per miner with its stats, ASICs and history.
Each miner appears in Home Assistant over MQTT with the Bitaxe integration's sensors, a Mining
switch and a Restart button, so it replaces the integration.

[:books: Documentation](app-lottery/DOCS.md) · [:memo: Changelog](app-lottery/CHANGELOG.md) · [:lock: Security](app-lottery/SECURITY.md)

### <img src="app-meldkamer/icon.png" alt="" width="36" align="absmiddle"> [Meldkamer](app-meldkamer/)

![Version][meldkamer-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

P2000 FLEX pager decoder dashboard for Dutch emergency services, opened from the sidebar.
Decodes an RTL-SDR, HackRF or network `rtl_tcp` stream onto a live incident map with
street-level pins, statistics, Home Assistant sensors, events and text-to-speech.

[:books: Documentation](app-meldkamer/DOCS.md) · [:memo: Changelog](app-meldkamer/CHANGELOG.md) · [:lock: Security](app-meldkamer/SECURITY.md)

### <img src="app-marshal/icon.png" alt="" width="36" align="absmiddle"> [Marshal](app-marshal/)

![Version][marshal-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Keeps watch over your Marketplace integrations, opened from the sidebar. Reads the code of every
custom integration without running it, and ranks them by what deserves a second look: access to
credentials and personal data, risky code, internet hosts and patterns that slow Home Assistant
down. Checks a repository before you install it.

[:books: Documentation](app-marshal/DOCS.md) · [:memo: Changelog](app-marshal/CHANGELOG.md) · [:lock: Security](app-marshal/SECURITY.md)

### <img src="app-mqtt/icon.png" alt="" width="36" align="absmiddle"> [MQTT](app-mqtt/)

![Version][mqtt-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

The Mosquitto MQTT broker, set up like Home Assistant's Mosquitto app (Home Assistant users log
in, Home Assistant and other apps find it by themselves), with a dashboard: the clients and their
subscriptions, every topic as a tree with its value, the live traffic, the devices Home Assistant
gets over MQTT discovery, and statistics. Publish, clear retained messages, and switch Home
Assistant over from another broker in one click.

[:books: Documentation](app-mqtt/DOCS.md) · [:memo: Changelog](app-mqtt/CHANGELOG.md) · [:lock: Security](app-mqtt/SECURITY.md)

### <img src="app-mybrain/icon.png" alt="" width="36" align="absmiddle"> [MyBrain](app-mybrain/)

![Version][mybrain-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Everything you mean to look at later, shared from your phone in two taps: links, posts, videos and
notes. Each page is read and kept, sorted into a category with tags and what it is for (by an AI
Task entity in Home Assistant, or built-in rules), and found again by any word on it. An inbox to
work through, an overview of what is waiting and being forgotten, and items with a date in a
Home Assistant calendar.

[:books: Documentation](app-mybrain/DOCS.md) · [:memo: Changelog](app-mybrain/CHANGELOG.md) · [:lock: Security](app-mybrain/SECURITY.md)

### <img src="app-network/icon.png" alt="" width="36" align="absmiddle"> [Network](app-network/)

![Version][network-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Every device tracker in Home Assistant as a map of your network, like Visio but live. Drag
devices onto pages, group them per room or VLAN, connect them, give them the icon that fits and
rename them in Home Assistant from there. Overview pages that zoom in, networks and VLANs with
every address, who drops off the network and when, and your phones' tracks and heatmap.

[:books: Documentation](app-network/DOCS.md) · [:memo: Changelog](app-network/CHANGELOG.md) · [:lock: Security](app-network/SECURITY.md)

### <img src="app-nuclei/icon.png" alt="" width="36" align="absmiddle"> [Nuclei Scanner](app-nuclei/)

![Version][nuclei-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Internal vulnerability scanner, opened from the sidebar. Scans the devices Home Assistant's
trackers report as home on your own network, with nuclei and naabu: open ports, known CVEs and
exposed services, each as an issue you work through, with a security score and its trend.

[:books: Documentation](app-nuclei/DOCS.md) · [:memo: Changelog](app-nuclei/CHANGELOG.md) · [:lock: Security](app-nuclei/SECURITY.md)

### <img src="app-pgadmin4/icon.png" alt="" width="36" align="absmiddle"> [pgAdmin 4](app-pgadmin4/)

![Version][pgadmin4-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Web-based administration for PostgreSQL, opened from the sidebar. Registers the TimescaleDB
app automatically. Apache 2.0, derived from an earlier add-on (see its NOTICE).

[:books: Documentation](app-pgadmin4/DOCS.md) · [:memo: Changelog](app-pgadmin4/CHANGELOG.md) · [:lock: Security](app-pgadmin4/SECURITY.md)

### <img src="app-proxmox/icon.png" alt="" width="36" align="absmiddle"> [Proxmox](app-proxmox/)

![Version][proxmox-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Unofficial dashboard for your Proxmox VE cluster, opened from the sidebar. The datacenter on one
overview with health checks, a page per node and guest, storage with a fill-up forecast, backups
with RPO and RTO at a glance (and your Proxmox Backup Server, if you like), the network as a map
and as VLAN lanes to drag guests between, and the firewall as a flow per guest with drag-and-drop
rules and the log with statistics. Read-only unless you allow changes.

[:books: Documentation](app-proxmox/DOCS.md) · [:memo: Changelog](app-proxmox/CHANGELOG.md) · [:lock: Security](app-proxmox/SECURITY.md)

### <img src="app-proxmox-bs/icon.png" alt="" width="36" align="absmiddle"> [Proxmox Backup Server](app-proxmox-bs/)

![Version][proxmox-bs-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Unofficial: a real Proxmox Backup Server for your Proxmox VE backups, to put an unused Home
Assistant Blue, Green or Raspberry Pi to work as a low-power backup box. PBS's own packages,
unchanged: the original API, web interface and console on port 8007, and PBS's Disks page for
SATA, NVMe or USB disks. The app mounts them, follows them when unplugged and protects Home
Assistant's own disk.

[:books: Documentation](app-proxmox-bs/DOCS.md) · [:memo: Changelog](app-proxmox-bs/CHANGELOG.md) · [:lock: Security](app-proxmox-bs/SECURITY.md)

### <img src="app-repair/icon.png" alt="" width="36" align="absmiddle"> [Repair](app-repair/)

![Version][repair-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Finds what is wrong in Home Assistant, explains it and repairs it, opened from the sidebar.
Devices that don't answer, failed integrations, faulty automations, things left behind, broken
references and the log sorted by what each line is about. Repairs where Home Assistant's API
allows one, and a Clean up page that removes an entity or device with its history and statistics.

[:books: Documentation](app-repair/DOCS.md) · [:memo: Changelog](app-repair/CHANGELOG.md) · [:lock: Security](app-repair/SECURITY.md)

### <img src="app-rewind/icon.png" alt="" width="36" align="absmiddle"> [Rewind](app-rewind/)

![Version][rewind-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

A recorder for your doorbell and cameras, opened from the sidebar. Every ding and motion from
Ring and EZVIZ is kept: Ring's clip is downloaded when it is ready, EZVIZ's motion picture saved.
A timeline per camera, a searchable library, charts of when things happen and of the camera
batteries, and notifications with the picture. Reads everything from Home Assistant.

[:books: Documentation](app-rewind/DOCS.md) · [:memo: Changelog](app-rewind/CHANGELOG.md) · [:lock: Security](app-rewind/SECURITY.md)

### <img src="app-scanner/icon.png" alt="" width="36" align="absmiddle"> [Scanner](app-scanner/)

![Version][scanner-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Makes a USB or network scanner a scanner for the whole house, opened from the sidebar. Every
option the scanner has, a preview to choose the area on, batches from the feeder or on a timer
from the glass, and pages to turn and reorder before they become a document. Documents are
searchable PDFs in an archive, to download or to copy to a network share.

[:books: Documentation](app-scanner/DOCS.md) · [:memo: Changelog](app-scanner/CHANGELOG.md) · [:lock: Security](app-scanner/SECURITY.md)

### <img src="app-sdradio/icon.png" alt="" width="36" align="absmiddle"> [SDRadio](app-sdradio/)

![Version][sdradio-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

A software defined radio receiver in Home Assistant, with an RTL-SDR, HackRF or `rtl_tcp`
server: a receiver front panel with a display, knobs, tune dial and keypad, a live spectrum and
waterfall, listening in the browser (AM, NFM, WFM, SSB, CW), scanning of stored channels, bands
and ranges, and every channel and transmission kept in a database with CSV import, statistics
and backups.

[:books: Documentation](app-sdradio/DOCS.md) · [:memo: Changelog](app-sdradio/CHANGELOG.md) · [:lock: Security](app-sdradio/SECURITY.md)

### <img src="app-tesla/icon.png" alt="" width="36" align="absmiddle"> [Tesla](app-tesla/)

![Version][tesla-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Unofficial Tesla logger and dashboard, opened from the sidebar. Records every trip and charging
session on a live map, with statistics on distance, energy, consumption, charging and
battery health. Runs entirely on your Home Assistant; no cloud, no telemetry.

[:books: Documentation](app-tesla/DOCS.md) · [:memo: Changelog](app-tesla/CHANGELOG.md) · [:lock: Security](app-tesla/SECURITY.md)

### <img src="app-timescaledb/icon.png" alt="" width="36" align="absmiddle"> [TimescaleDB](app-timescaledb/)

![Version][timescaledb-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

PostgreSQL with the TimescaleDB time-series extension plus PostGIS, pgvector, pg_cron,
pgAgent and TimescaleDB Toolkit. Apache 2.0, derived from an earlier add-on (see its NOTICE).
Pairs with the [Chronicle](https://github.com/cyberjunky/home-assistant-chronicle) integration
and [app](app-chronicle/) for long-term history.

[:books: Documentation](app-timescaledb/DOCS.md) · [:memo: Changelog](app-timescaledb/CHANGELOG.md) · [:lock: Security](app-timescaledb/SECURITY.md)

### <img src="app-toon/icon.png" alt="" width="36" align="absmiddle"> [Toon](app-toon/)

![Version][toon-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Logger and dashboard for a rooted Toon thermostat, opened from the sidebar. Reads boiler,
heating, energy and health values from the Toon's message bus over one SSH connection,
imports its history and logs every outage. Read-only, published to Home Assistant over MQTT.

[:books: Documentation](app-toon/DOCS.md) · [:memo: Changelog](app-toon/CHANGELOG.md) · [:lock: Security](app-toon/SECURITY.md)

### <img src="app-vigil/icon.png" alt="" width="36" align="absmiddle"> [Vigil](app-vigil/)

![Version][vigil-version-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

Logs, metrics and alerts for your network and servers, opened from the sidebar. Syslog from
routers, switches and servers, OpenTelemetry and JSON from Vector or the OpenTelemetry
Collector, Prometheus exporters and the FRITZ!Box, stored in its own database on the
[Chronicle](app-chronicle/) app. Searchable logs, charts and dashboards, alerts as Home
Assistant notifications, and log patterns, anomaly bands and "what changed?" for any moment.

[:books: Documentation](app-vigil/DOCS.md) · [:memo: Changelog](app-vigil/CHANGELOG.md) · [:lock: Security](app-vigil/SECURITY.md)

## Releases

Each app is versioned on its own, following [Semantic Versioning](https://semver.org/):
`MAJOR` for incompatible changes, `MINOR` for new features, `PATCH` for fixes. The
version in an app's `config.yaml` is what Home Assistant offers as an update; the
matching entry in its `CHANGELOG.md` describes what changed.

Images are built by GitHub Actions and published to the GitHub Container Registry.
Every push to `main` builds the apps whose files changed and pushes
`ghcr.io/cyberjunky/<app>:<version>` plus `latest` for every architecture the app
supports, unless that version is already published. Raising the version in an app's
`config.yaml` together with its changelog entry is therefore the whole release. Pull
requests only test-build.

## 💖 Support This Project

If you find these apps useful, please consider supporting their continued development
and maintenance:

### 🌟 Ways to Support

- **⭐ Star this repository** - Help others discover the project
- **💰 Financial Support** - Contribute to development and hosting costs
- **🐛 Report Issues** - Help improve stability and compatibility
- **📖 Spread the Word** - Share with other Home Assistant users

### 💳 Financial Support Options

[![Donate via PayPal](https://img.shields.io/badge/Donate-PayPal-blue.svg?style=for-the-badge&logo=paypal)](https://www.paypal.me/cyberjunkynl/)
[![Sponsor on GitHub](https://img.shields.io/badge/Sponsor-GitHub-red.svg?style=for-the-badge&logo=github)](https://github.com/sponsors/cyberjunky)

Every contribution, no matter the size, makes a difference and is greatly appreciated! 🙏

## Community

Questions, ideas or just want to chat? Join The Junkyard on Discord:

<a href="https://discord.gg/hUBQxRhJCU">
  <img src="https://raw.githubusercontent.com/cyberjunky/cyberjunky/main/assets/junkyard-discord.svg"
       alt="Join The Junkyard on Discord" width="600">
</a>

## License

Unless an app folder contains its own `LICENSE` file, this repository is licensed under the
MIT License - see the [LICENSE](LICENSE) file for details. Apps derived from other projects
keep that project's license and a `NOTICE` file with attribution in their own folder. The
software each app packages keeps its own license, noted in the app's README.

---

[commits-shield]: https://img.shields.io/github/commit-activity/y/cyberjunky/home-assistant-apps.svg?style=for-the-badge
[commits]: https://github.com/cyberjunky/home-assistant-apps/commits/main
[license-shield]: https://img.shields.io/github/license/cyberjunky/home-assistant-apps.svg?style=for-the-badge
[maintenance-shield]: https://img.shields.io/badge/maintainer-cyberjunky-blue.svg?style=for-the-badge
[aarch64-shield]: https://img.shields.io/badge/aarch64-yes-green.svg?style=for-the-badge
[amd64-shield]: https://img.shields.io/badge/amd64-yes-green.svg?style=for-the-badge
[bitcoin-node-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-bitcoin-node%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[repair-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-repair%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[rewind-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-rewind%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[pgadmin4-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-pgadmin4%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[timescaledb-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-timescaledb%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[dishylink-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-dishylink%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[goodwe-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-goodwe%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[meldkamer-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-meldkamer%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[marshal-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-marshal%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[mqtt-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-mqtt%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[garminconnect-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-garminconnect%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[tesla-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-tesla%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[toon-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-toon%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[arcade-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-arcade%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[chronicle-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-chronicle%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[fireservicerota-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-fireservicerota%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[flipper-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-flipper%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[knxray-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-knxray%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[lottery-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-lottery%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[freqtrade-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-freqtrade%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[nuclei-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-nuclei%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[sdradio-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-sdradio%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[dashboard-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-dashboard%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[mybrain-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-mybrain%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[network-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-network%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[proxmox-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-proxmox%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[proxmox-bs-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-proxmox-bs%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[scanner-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-scanner%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[vigil-version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-vigil%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
