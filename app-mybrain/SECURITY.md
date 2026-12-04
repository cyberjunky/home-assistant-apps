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

- **What you save.** Links, the text you share with them, your notes, and the
  title, picture and text of each page, in a SQLite database and a folder of
  thumbnails in the app's own storage. Files you add with 📎 Files are kept as
  they are, under a random name, in a folder of their own. They are all in Home
  Assistant's backups of the app. Nothing leaves Home Assistant except as listed
  below.
- **Saved files are shown, never run.** The page serves a file only to someone
  who may see its item. Pictures, PDFs, video and sound are shown as they are;
  HTML, SVG, scripts and other text are only ever sent as plain text, and
  anything else as a download, all with `nosniff` and (except PDFs, which
  Chrome won't show otherwise) a sandboxing Content Security Policy. Uploads
  are only taken with the page's own header, which another site can't send
  without the browser asking first.
- **It fetches the links you save.** Each link is opened once (and again when
  you press Read again), from your Home Assistant, with a user agent that names
  the app. The site sees your home's address, as it would from your browser.
  Posts on X are read through FixTweet's public API (`api.fxtwitter.com`) and,
  failing that, X's own oEmbed; YouTube videos through YouTube's oEmbed.
- **Never into your home network.** A link to a private, local or bare host
  name, or to a name that resolves to one, is saved but not opened, and every
  redirect is checked the same way. The app holds no logins and sends no
  cookies.
- **AI sorting sends a summary of the item.** With an AI Task entity set in
  `ai_task_entity`, the source, link, title, description, your
  note, the first 2,500 characters of the page (or of a text or code file) and up to 60 of your existing
  tags go to that entity, and so to the AI service its integration uses. Leave
  `ai_task_entity` empty to keep everything at home.
- **Rights it asks for.** `homeassistant_api` only: to receive the
  `mobile_app.share` events, read the device names (to show which phone shared
  something), call the AI Task entity you set, set `sensor.mybrain_inbox` and
  `sensor.mybrain_next`, and read and change the events of one calendar.
- **The browser extension** (optional, in `browser-extension`) keeps a
  long-lived access token of an administrator in that browser's extension
  storage and sends it only to the Home Assistant address you give it. It asks
  for permission to reach that one address, and sends the page's address and
  title, plus your note or selected text, when you save. Files go to MyBrain's
  page through Home Assistant's ingress: with the token it asks Home Assistant's
  websocket for MyBrain's ingress address and a session, as the Home Assistant
  page does, and puts that session on the one upload request (a rule only for
  requests from the extension itself, removed right after). It reads no pages by
  itself. Revoke the token in Home Assistant to cut it off.
- **The calendar.** With `calendar_sync` on, the title, link and note of each
  open item with a date are written to `calendar.mybrain` (or
  `calendar_entity`). The app only changes and removes events that end in its
  own marker line; other events in that calendar are left alone.
- **Per user, decided by Home Assistant.** A share belongs to the user the
  phone is signed in as (the event's context); the page belongs to the user
  Home Assistant's ingress says is looking (`X-Remote-User-Id`). Every request
  must come from the ingress proxy, so another app on the network can't claim
  to be someone else. Only the owner changes or deletes an item.
- **Private by default, shared on request.** A new item is only seen by its
  owner until they share it with the household (with `share_by_default` on,
  the other way round). A private item is not shown to others, not in the
  household calendar, and not in what others can copy. Administrators of Home Assistant can of course read the app's database
  through a backup.
- **Only from Home Assistant's signed-in ingress.** Adding, changing and
  deleting are accepted from the ingress proxy and as JSON only. The panel is
  open to every user, not only administrators.
- **No telemetry.** Besides the sites you save and the AI you choose, the app
  talks to nothing.

When reporting or attaching screenshots, check them for links and notes you
would rather not share.
