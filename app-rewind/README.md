[![Version][version-shield]][changelog]
[![GitHub Activity][commits-shield]][commits]
[![License][license-shield]](https://github.com/cyberjunky/home-assistant-apps/blob/main/app-rewind/LICENSE)
![Project Maintenance][maintenance-shield]
![Supports aarch64 Architecture][aarch64-shield]
![Supports amd64 Architecture][amd64-shield]

[![Donate via PayPal](https://img.shields.io/badge/Donate-PayPal-blue.svg?style=for-the-badge&logo=paypal)](https://www.paypal.me/cyberjunkynl/)
[![Sponsor on GitHub](https://img.shields.io/badge/Sponsor-GitHub-red.svg?style=for-the-badge&logo=github)](https://github.com/sponsors/cyberjunky)

# Rewind App for Home Assistant

<img src="https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-rewind/icon.png" alt="Rewind" width="128" align="right">

A recorder for your doorbell and cameras. Every ding and every motion from your Ring and EZVIZ
cameras is kept: Ring's clip is downloaded as soon as it is ready, EZVIZ's motion picture is
saved, and with the custom EZVIZ integration its clip too. Browse them like on a video recorder, with a timeline of the day per camera, search the
whole library, see when things happen, follow your camera batteries, and get a notification on
your phone with the picture.

Rewind reads everything from the Ring and EZVIZ integrations in Home Assistant: it holds no
Ring or EZVIZ login of its own.

![The recorder: the cameras, the player and the day's timeline (light theme)](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-rewind/screenshots/recorder-light.webp)

<details>
<summary>More screenshots</summary>

![The library: search, filters and every event by day](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-rewind/screenshots/library-light.webp)

![Insights: events per day, when they happen, storage and batteries](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-rewind/screenshots/insights-light.webp)

![Settings: storage, notifications and the cameras](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-rewind/screenshots/settings-light.webp)

![The recorder in the dark theme](https://raw.githubusercontent.com/cyberjunky/home-assistant-apps/main/app-rewind/screenshots/recorder-dark.webp)

</details>

## Supported Features

- 📼 **A recorder** — The cameras with their latest event, a big player with the time on screen, previous and next, speed, and a 24-hour timeline per camera: click a mark to play it
- 🔔 **Ring** — Dings and motion, with what Ring saw (a person, a vehicle, a package); the clip from Ring's cloud is downloaded as soon as it is ready
- 📷 **EZVIZ** — Motion, with the picture the camera took and what it recognised; with the [custom EZVIZ integration](https://github.com/cyberjunky/home-assistant-ezviz) also the clip from the camera itself, for a person or for every motion, converted from 4K HEVC so every browser plays it
- 🎯 **Only what you want** — Choose the events to keep (ding, person, vehicle, package, loitering, plain motion) and cameras to ignore
- 🔎 **A library to search** — By camera, what was seen, date and your own notes; thumbnails grouped by day, and moving over one runs through the clip
- ⭐ **Keep what matters** — Star an event and it is never cleaned up; add a note ("the postman")
- 📤 **Upload your own videos** — A clip from your phone or the camera's own app, linked to one of the cameras and starred so it stays
- 📊 **Insights** — Events per day by what was seen, when in the week things happen, per camera, and storage use
- 🔋 **Battery log** — Every camera's battery level over time in a chart, with a warning when one runs low
- 📲 **Notifications** — A ding, a person or a package on your phone with the picture, motion at most once per quiet time, and problems (disk almost full, a low battery, a clip that couldn't be saved) in Home Assistant too
- 🗂️ **Your folder** — Clips under /media (they also show in Home Assistant's media browser) or /share, cleaned up after the days you choose or when they reach a size
- 🤖 **For automations** — `rewind_event` and `rewind_saved` on Home Assistant's event bus, with the clip's path

## Requirements

- Home Assistant with the Supervisor (Home Assistant OS or Supervised)
- The Ring integration (built in, or the custom [python-ring](https://github.com/cyberjunky/home-assistant-ring) version) and/or the EZVIZ integration
- For EZVIZ clips: the custom [EZVIZ integration](https://github.com/cyberjunky/home-assistant-ezviz) (pyezvizapi 2.x with its `ezviz.save_clip` service)
- For Ring clips: a **Ring Protect** subscription (without it Ring keeps no recordings), and the Ring camera's **Last recording** entity enabled (Rewind offers to do that)

## Installation

[![Open your Home Assistant instance and show the add add-on repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fcyberjunky%2Fhome-assistant-apps)

Alternatively:

1. Go to **Settings → Apps → App Store**
2. Open the menu (⋮) and choose **Repositories**
3. Add `https://github.com/cyberjunky/home-assistant-apps`
4. Install **Rewind**
5. Start the app and open **Rewind** from the sidebar

Your Ring and EZVIZ cameras are found by themselves. See the [documentation](DOCS.md) for the
options, notifications and what each camera can give.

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

This project is licensed under the MIT License - see the [LICENSE](https://github.com/cyberjunky/home-assistant-apps/blob/main/app-rewind/LICENSE) file for
details.

---

[version-shield]: https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcyberjunky%2Fhome-assistant-apps%2Fmain%2Fapp-rewind%2Fconfig.yaml&query=%24.version&label=version&style=for-the-badge
[changelog]: https://github.com/cyberjunky/home-assistant-apps/blob/main/app-rewind/CHANGELOG.md
[commits-shield]: https://img.shields.io/github/commit-activity/y/cyberjunky/home-assistant-apps.svg?style=for-the-badge
[commits]: https://github.com/cyberjunky/home-assistant-apps/commits/main
[license-shield]: https://img.shields.io/github/license/cyberjunky/home-assistant-apps.svg?style=for-the-badge
[maintenance-shield]: https://img.shields.io/badge/maintainer-cyberjunky-blue.svg?style=for-the-badge
[aarch64-shield]: https://img.shields.io/badge/aarch64-yes-green.svg?style=for-the-badge
[amd64-shield]: https://img.shields.io/badge/amd64-yes-green.svg?style=for-the-badge
