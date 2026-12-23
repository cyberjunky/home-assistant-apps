[![Version][version-shield]][changelog]
[![GitHub Activity][commits-shield]][commits]
[![License][license-shield]](https://github.com/cyberjunky/home-assistant-apps/blob/main/app-toon/LICENSE)
![Project Maintenance][maintenance-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

[![Donate via PayPal](https://img.shields.io/badge/Donate-PayPal-blue.svg?style=for-the-badge&logo=paypal)](https://www.paypal.me/cyberjunkynl/)
[![Sponsor on GitHub](https://img.shields.io/badge/Sponsor-GitHub-red.svg?style=for-the-badge&logo=github)](https://github.com/sponsors/cyberjunky)

# Toon App for Home Assistant

<img src="https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/icon.png" alt="Toon" width="128" align="right">

> **Unofficial.** An independent project, not affiliated with, endorsed by or sponsored by Eneco or Quby.

Logger and dashboard for a rooted Toon thermostat — reads boiler, heating and energy values
straight from the Toon's internal message bus, stores them locally and publishes them to
Home Assistant over MQTT. It also keeps track of the Toon's own health and of every time it
dropped off the network.

Toon runs entirely on your Home Assistant, with no cloud service and no telemetry. Everything
it records stays in the app's data folder and is included in your Home Assistant backups.

**It can change one thing: your thermostat**, from the Dashboard's controls and the Program page.
Those are the setpoint, the presets and their temperatures, and the week program, and nothing else.
Set `read_only` to turn them off.

![Dashboard: room, burner, water pressure, power and gas now, the heating system with its supply and return temperature, and the thermostat's setpoint, presets and week program (light theme)](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/dashboard-light.webp)

**The heating system as a scene** — choose *Scene* above the heating system; the arrows move along the pipes while the burner is on

<img src="https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/scene-light.webp" alt="The heating system as a scene: gas meter, boiler, radiator, tap and thermostat while heating (light theme)" width="560">

**Optimizer** — advice from your own measurements, with what each change saves

![Optimizer: advice about Comfort, Sleep and the boiler's heating water with the savings in euro and m³, what was checked, and the boiler's temperatures while warming up (light theme)](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/optimizer-light.webp)

<details>
<summary>More screenshots</summary>

**Dashboard, the last 24 hours** — room and boiler temperatures with the burner's periods behind them, power from and to the grid, gas per hour and the water pressure
![Dashboard charts](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/charts-light.webp)

**Electricity** — a year per month: from and to the grid per tariff, power, costs and the night base load
![Electricity](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/electricity-light.webp)

**Gas & heating** — gas per week next to a year earlier, its costs, and when in the week it is used
![Gas and heating](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/gas-light.webp)

**Day detail** — one day on one timeline: gas per hour, boiler temperatures, modulation, room and water pressure
![Day detail](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/day-light.webp)

**Optimizer, your house** — gas against the outside temperature, how the room cools in the evening, and what a cold day takes
![Optimizer, your house](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/optimizer-house-light.webp)

**Optimizer, tests** — whether a change really helped, for the same weather
![Optimizer, tests](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/optimizer-tests-light.webp)

**Info** — the Toon's own health and every outage, as a restart or a lost connection
![Info](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/info-light.webp)

**Dashboard in the dark theme**
![Dashboard in the dark theme](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/dashboard-dark.webp)

**The scene with the hot water running** (dark theme)

<img src="https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/scene-dark.webp" alt="The heating system as a scene while the tap runs (dark theme)" width="560">

**Boiler** — burner starts and short runs, the boiler's hour counters and burner time per state (dark theme)
![Boiler](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-toon/screenshots/boiler-dark.webp)

</details>

The screenshots show a simulated house, not a real one.

## Supported Features

- 🔌 **One connection** — A single SSH session carries everything, and reconnects by itself after the network or the Toon has been away
- 🔥 **Boiler values the web API doesn't have** — Supply and return temperature, burner hours, hot water burner hours, failed starts, fault codes
- ⚡ **Live** — The Toon pushes changes as they happen: power and meters about every 10 seconds
- 🏠 **Two views of the heating system** — A simple diagram, or a drawn scene of the house with pipes that move
- 📈 **History** — Up to 10 years of the Toon's own meter history is imported, and gaps from outages are filled in afterwards
- 💡 **Optimizer** — Advice from your own measurements with the savings in m³ and euro, how your house holds its heat, and tests that show whether a change helped
- 🩺 **The Toon's health** — Memory, uptime, WiFi signal, dropped packets and clock offset
- 🕵️ **Why it went away** — Each outage is logged as a restart of the Toon or as a lost connection
- 📨 **MQTT discovery** — The Toon appears in Home Assistant as a device with all its sensors

## Requirements

- A rooted Toon with SSH access and its original software. Tested on a Toon 1 with firmware 6.3.30 and a meter adapter
- An MQTT broker for the entities in Home Assistant (optional; the dashboard works without one)

## Installation

[![Open your Home Assistant instance and show the add add-on repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fcyberjunky%2Fhome-assistant-apps)

Alternatively:

1. Go to **Settings → Apps → App Store**
2. Open the menu (⋮) and choose **Repositories**
3. Add `https://github.com/cyberjunky/home-assistant-apps`
4. Install **Toon**
5. Enter your Toon's address and root password under `ssh` in the app's configuration
6. Start the app and open **Toon** from the sidebar

## Configuration

Toon needs the SSH details of your Toon; the other options cover the history import, how long
samples are kept and the MQTT broker. See [DOCS.md](https://github.com/cyberjunky/home-assistant-apps/blob/main/app-toon/DOCS.md) for every option, how it works
and what the dashboard shows.

## Toon tweaks

Optional changes on the Toon itself, so that its Wi-Fi comes back by itself after a drop: a
Wi-Fi watchdog in place of the daily reboot, and Wi-Fi driver options. See
[toontweaks](https://github.com/cyberjunky/home-assistant-apps/blob/main/app-toon/toontweaks/README.md) for what they do and how to install them.

## Disclaimer

This app is an independent project. It is not affiliated with, endorsed by or sponsored by
Eneco or Quby; "Toon" is a trademark of its owner. It uses the Toon's internal message bus,
which is not an official interface and can change without notice. Rooting a Toon and giving
an app root access to it is at your own risk.

## 💖 Support This Project

If you find this app useful, please consider supporting its continued development and
maintenance:

### 🌟 Ways to Support

- **⭐ Star this repository** - Help others discover the project
- **💰 Financial Support** - Contribute to development and hosting costs
- **🐛 Report Issues** - Help improve stability and compatibility
- **📖 Spread the Word** - Share with other Home Assistant users

### 💳 Financial Support Options

[![Donate via PayPal](https://img.shields.io/badge/Donate-PayPal-blue.svg?style=for-the-badge&logo=paypal)](https://www.paypal.me/cyberjunkynl/)
[![Sponsor on GitHub](https://img.shields.io/badge/Sponsor-GitHub-red.svg?style=for-the-badge&logo=github)](https://github.com/sponsors/cyberjunky)

Every contribution, no matter the size, makes a difference and is greatly appreciated! 🙏

## License

This project is licensed under the MIT License - see the [LICENSE](https://github.com/cyberjunky/home-assistant-apps/blob/main/app-toon/LICENSE) file for
details.

---

[version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-toon%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[changelog]: https://github.com/cyberjunky/home-assistant-apps/blob/main/app-toon/CHANGELOG.md
[commits-shield]: https://img.shields.io/github/commit-activity/y/cyberjunky/home-assistant-apps.svg?style=for-the-badge
[commits]: https://github.com/cyberjunky/home-assistant-apps/commits/main
[license-shield]: https://img.shields.io/github/license/cyberjunky/home-assistant-apps.svg?style=for-the-badge
[maintenance-shield]: https://img.shields.io/badge/maintainer-cyberjunky-blue.svg?style=for-the-badge
[aarch64-shield]: https://img.shields.io/badge/aarch64-yes-green.svg?style=for-the-badge
[amd64-shield]: https://img.shields.io/badge/amd64-yes-green.svg?style=for-the-badge
