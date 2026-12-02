# Home Assistant App: Rewind

A recorder for your doorbell and cameras: every ding and motion from Ring and EZVIZ is kept as a
clip or picture, to browse, search and play back. Open it from the sidebar.

## Configuration

Settings → Apps → Rewind → Configuration:

| Option | What it does |
| --- | --- |
| `record_events` | Which events are kept: `ding` (the doorbell button), `human` (a person), `moving_vehicle`, `package_delivery`, `package_pickup`, `loitering`, and `motion` (motion the camera can't tell more about). Leave `motion` out to keep only what a camera recognised. |
| `ignore_cameras` | Names of cameras, as in Home Assistant, whose events are never kept or notified. |
| `log_level` | Amount of logging. |

Everything else is set in the app itself, under **Settings**: where the clips go, how long they
are kept, notifications, and per camera a switch and a name of its own.

## What each camera gives

Rewind finds the cameras in Home Assistant's Ring and EZVIZ integrations. It holds no Ring or
EZVIZ login: everything comes through Home Assistant.

**Ring** (the built-in integration or the custom
[python-ring](https://github.com/cyberjunky/home-assistant-ring) one)

- The ding and motion **event entities** start an event. The custom integration also tells what
  Ring saw: a person, a vehicle, a package delivered or picked up, someone loitering.
- The **Last recording** camera points at the clip in Ring's cloud once Ring has it ready, usually
  within a minute. Rewind downloads it and makes a thumbnail and a preview strip.
- This needs **Ring Protect**: without it Ring keeps no recordings and the event stays without a clip.
- Home Assistant has the Last recording camera **disabled** by default. Rewind shows this at the
  top and offers **Enable clips** under Settings → Cameras; Home Assistant reloads the Ring
  integration about 30 seconds later.
- **Save last recording** (Settings → Cameras) puts the camera's latest recording in the library
  now, for example to try it out.

**EZVIZ**

- The motion sensor starts an event, and the **Last motion image** is kept with it. The "last
  alarm type" tells whether it was a person or a vehicle.
- The clip is on the camera itself (an SD card, or built in on battery cameras), not in EZVIZ's
  cloud unless you have CloudPlay. Home Assistant's own EZVIZ integration can't reach it; the
  custom [EZVIZ integration](https://github.com/cyberjunky/home-assistant-ezviz) can, with its
  `ezviz.save_clip` service. With that installed, choose per camera under **Settings → Cameras**:
  - **Clips: off** (the default) — pictures only.
  - **Clips: a person** — the clip when the camera saw a person, a picture for other motion.
  - **Clips: every motion**.
- A battery camera stays awake while its clip comes through EZVIZ's relay, about a minute for a
  10-second clip, so choose what is worth it. Rewind asks right after the alarm, while the camera
  is still awake; the integration wakes it once only if it has gone back to sleep.
- The camera records 4K HEVC, which most browsers can't play: Rewind converts the clip to H.264
  (**Clips for the browser**, under Settings → Storage) and keeps the camera's own file next to
  it if you like (**Orig** in the player downloads it). Converting takes some CPU: on a Raspberry
  Pi expect up to a minute per clip.
- The integration writes the clip into Rewind's folder, so that folder must be one Home Assistant
  may write to: under `/media` it is; under `/share` add it to `allowlist_external_dirs`.

An event waits up to 15 minutes for its clip (3 for a picture). What doesn't come is marked
**missed**, with the reason. A ding that comes with motion is one event.

## Using it

- **Recorder** — The cameras on the left with their latest event, events today and battery; click
  one to see only that camera. The player shows the camera and time on screen. Below it the day's
  timeline: one row per camera, a mark per event in its colour; click a mark (or anywhere on a row
  for the nearest event). ‹ › go a day back or on; click the date to pick one. Keys: ← → previous
  and next, space play and pause, `s` star, Delete delete.
- **Library** — Everything, newest first, grouped by day. Search the camera, what was seen and your
  notes; filter by kind, camera, dates, starred, or clips only. Move over a thumbnail to run
  through the clip; click it to play it in the recorder. **Select** picks several to delete them
  together: tap the cards (shift-click for a range), **Select day**, or **Select all shown**.
- **Insights** — Events per day by what was seen (click a day for its timeline), a week of hours,
  what was seen, per camera, storage, and the battery levels over time.
- **Star** an event to keep it: starred events are never cleaned up. A **note** is searchable.
- **Upload** a video from elsewhere (a phone, the camera's own app, an old clip) with **Upload**
  in the Library or **+ Upload** above the cameras. Pick the camera it belongs to, what it shows, a
  note, and when it was recorded: left empty, that is the time written inside the video, else the
  file's own date. It is starred by default, so the clean-up leaves it alone; without the star it
  is cleaned up like any other event, by the date it was recorded (an old video goes at the next
  clean-up). H.264 is kept as it is; anything else is converted like EZVIZ clips (Settings →
  Storage). Uploads are at most 8 GB, and filter as **Uploaded** in the Library.

## Storage

Under **Settings → Storage**:

- **Folder** — Under `/media` or `/share`. Under `/media` the clips also show in Home Assistant's
  media browser (Media → My media), and notifications can show their picture. A camera gets a
  folder, a day a folder within it: `/media/rewind/front-door/2026-11-30/203512-ding-117.mp4`,
  with the thumbnail (`.jpg`) and preview strip (`.strip.jpg`) next to it.
- **Keep for** — Days; 0 keeps everything.
- **At most** — GB; the oldest events go first. 0 is no limit.
- **Clips for the browser** — The width EZVIZ clips are converted to (H.264); or keep the
  camera's file only. **Keep the camera's own file too** keeps the 4K original next to it.

Clean-up runs every hour. Starred events always stay. Changing the folder doesn't move the clips
already there: move the folder's contents yourself and they keep working. The list of events (the
library index) is in the app's own data, so it is in Home Assistant's backups; the clips
themselves are only if your backups include the media folder.

## Notifications

Under **Settings → Notifications**, pick a notify service (your phone's companion app is
`notify.mobile_app_<phone>`), and what to send:

- **Doorbell ding** — Always sent, with the door's picture.
- **A person**, **A package**, **Any motion** — With the camera's picture. Motion from one camera
  is sent at most once per **quiet time**.
- **Clip saved** — When the clip is in the library, with its thumbnail.
- **Problems** — A camera battery below the level you set, the disk fuller than the share you set,
  a clip that couldn't be saved, a storage folder that can't be written. These also show in Home
  Assistant's notifications, and are sent at most twice a day.

**Send a test** shows how they look.

Tapping a notification on the phone opens Rewind; a saved clip opens at that clip.

**Telegram** gets the clip itself as a video (the picture when the clip is over Telegram's 50 MB,
or for a ding or motion before the clip is there) and an **Open Rewind** button. Pick
**Telegram bot (clips as video)** (the Telegram bot integration) or your `notify.telegram…`
service. This needs:

- The clips under **/media** (Settings → Storage): Home Assistant may send files from there
  without any setup.
- An **https** address for Home Assistant for the button: the external URL (Settings → System →
  Network) or Home Assistant Cloud's remote address. Without one the message comes without
  the button.

## For automations

Every event is on Home Assistant's event bus:

- `rewind_event` — when something happens: `camera`, `device_id`, `kind` (ding, motion,
  recording), `label` (human, moving_vehicle, ...), `status`, `id`.
- `rewind_saved` — when its clip or picture is in the library, with `video` and `picture` (paths
  on disk) and, under /media, `video_url` and `picture_url` (`/media/local/...`).

```yaml
triggers:
  - trigger: event
    event_type: rewind_saved
    event_data:
      kind: ding
actions:
  - action: notify.mobile_app_tablet
    data:
      message: "{{ trigger.event.data.camera }}"
      data:
        image: "{{ trigger.event.data.picture_url }}"
```

## Good to know

- Rewind is only reachable through Home Assistant's sidebar: the clips are of your front door.
  Anyone who can open the app can watch, download and delete them.
- After a restart Ring's event entities come back with the time of their last event; Rewind only
  counts an event whose time is less than two minutes old, so a restart doesn't start an event.
- Battery levels are logged when they change, and kept for 400 days.

## Development

The app runs without Home Assistant against a stand-in (`tools/mock_ha.py`) with two Ring
cameras and an EZVIZ camera, and `tools/seed_demo.py` fills a library with a month of invented
events and test clips (ffmpeg needed):

```sh
export REWIND_DATA_DIR=/tmp/rewind/data REWIND_STORAGE_ROOTS=/tmp/rewind/media
echo '{"storage_path": "/tmp/rewind/media/rewind"}' > $REWIND_DATA_DIR/settings.json   # after mkdir -p
python3 tools/seed_demo.py 30
python3 tools/mock_ha.py &                                              # port 8125
REWIND_SUPERVISOR_URL=http://127.0.0.1:8125 SUPERVISOR_TOKEN=mock-token REWIND_DEV=1 \
REWIND_PORT=8099 python3 -m src                                         # http://localhost:8099
curl http://localhost:8125/mock/ding                                    # a ding; the clip follows
curl "http://localhost:8125/mock/motion?label=human"                    # a person
curl http://localhost:8125/mock/garden                                  # EZVIZ motion with a picture
```

For screenshots from real footage, `REWIND_DEMO_VIDEO=<a camera clip>` makes the seeder cut its
clips from that video (cropped, mirrored and darkened, without the camera's own date and time),
and `REWIND_MOCK_GARDEN=1` gives the stand-in's cameras garden names and no doorbell to match.
Keep such a video out of the repository.

Against a real Home Assistant, with a long-lived access token: `REWIND_HA_URL=http://homeassistant.local:8123 SUPERVISOR_TOKEN=<token> REWIND_DEV=1 python3 -m src`.

The tests (`pytest`) need ffmpeg for the clip tests.
