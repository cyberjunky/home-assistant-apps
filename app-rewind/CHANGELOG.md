# Changelog

## 0.2.0

**After updating:** for EZVIZ clips, install the custom [EZVIZ integration](https://github.com/cyberjunky/home-assistant-ezviz) (HACS), then choose per camera under Settings → Cameras. Nothing changes until you do.

- **EZVIZ clips:** the video of an EZVIZ event, from the camera's own storage (SD card, or built in on battery cameras), through the custom EZVIZ integration's `ezviz.save_clip`. Per camera: **Clips: off** (the default), **a person**, or **every motion**. Rewind asks right after the alarm, while the camera is awake; a sleeping camera is woken once at most. A battery camera stays awake for about a minute per clip.
- **Clips for the browser:** EZVIZ records 4K HEVC, which most browsers can't play; Rewind converts it to H.264 (1280 wide by default, under Settings → Storage) and keeps the camera's own file if you like (**Orig** in the player downloads it).
- The player fits the screen better, so the timeline stays in view.
- The screenshots show real garden footage.

## 0.1.0

First version.

- **A recorder for Ring and EZVIZ:** every ding and motion becomes an event. Ring's clip is downloaded from Ring's cloud as soon as it is ready (Ring Protect needed); EZVIZ's motion picture is kept. Everything comes through Home Assistant's integrations; the app holds no Ring or EZVIZ login.
- **Recorder view:** the cameras with their latest event, a player with the camera and time on screen, previous/next, speed, and a 24-hour timeline per camera.
- **Library:** search by camera, what was seen and notes; filter by kind, camera, dates, starred and clips; thumbnails by day that run through the clip when you move over them.
- **Insights:** events per day by what was seen, when in the week things happen, per camera, storage, and every camera's battery level over time.
- **Choose what to keep:** `record_events` (ding, person, vehicle, package, loitering, plain motion) and `ignore_cameras` in the app configuration, and a switch per camera.
- **Notifications** through a notify service of your choice: a ding, a person, a package or any motion with the picture, a saved clip, and problems (a low battery, a nearly full disk, a clip that couldn't be saved), which also show in Home Assistant.
- **Storage:** a folder under /media (also in Home Assistant's media browser) or /share, cleaned up after a number of days or at a size; starred events are kept.
- **Automations:** `rewind_event` and `rewind_saved` on Home Assistant's event bus.
- **Ring's Last recording camera** is disabled in Home Assistant by default: Rewind shows it and enables it with one click.
