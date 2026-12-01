# Security Policy

## Supported versions

This is a personal project under active development. Only the latest released
version receives fixes. Please update to the newest version before reporting a
problem.

## Reporting a vulnerability

Please report security issues **privately**, not in a public issue:

1. Go to the repository's **Security** tab.
2. Choose **Report a vulnerability** (GitHub private vulnerability reporting).

Include what you found, how to reproduce it, and the app version. You will get
an acknowledgement as soon as possible. Please give a reasonable amount of time
for a fix before any public disclosure.

## What this app handles

So you know what is at stake:

- **Video of your home.** The clips and pictures are of your front door and
  garden. They are kept in the folder you choose under `/media` or `/share`;
  under `/media` everyone who can use Home Assistant's media browser can see
  them too.
- **Who can see them.** The app only answers Home Assistant's signed-in
  ingress proxy, not other apps or devices on the network. Anyone who can open
  the app from the sidebar can watch, download and delete every clip, so give
  the app only to users who may.
- **Home Assistant's API.** The app uses the Supervisor's token
  (`homeassistant_api`). It reads the device and entity registries, the states
  and the camera and image pictures; it fires `rewind_event` and
  `rewind_saved`, calls the notify service you chose and
  `persistent_notification.create`, `ezviz.save_clip` for the EZVIZ cameras you
  chose clips for (it writes into the clip folder), and, only when you press **Enable clips**,
  enables a Ring camera's Last recording entity. The token never reaches the
  browser.
- **No camera logins.** The app holds no Ring or EZVIZ account: it reads what
  the integrations in Home Assistant offer. A Ring clip is downloaded from the
  signed address the Ring integration gives; Home Assistant's token is never
  sent there.
- **What is kept.** The library index and settings are in the app's data
  (`/data`, in Home Assistant's backups). The clips are only in backups that
  include the media or share folder.
- **No telemetry.** The app makes no analytics or tracking calls.

When reporting or attaching logs, redact camera names and anything else you
don't want to share.
