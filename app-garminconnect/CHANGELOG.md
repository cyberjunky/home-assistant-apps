# Changelog

## 0.1.4

**After updating:** click **Settings → Data → Read stored answers again** once. It corrects the metabolic age, and the training status and load, of the days already fetched. The new data sets fetch their history by themselves.

- **Metabolic age in years:** Garmin sends it in milliseconds for some weigh-ins, which was stored as an age of billions.
- **Training status with more than one watch:** each day is taken from the watch that has a status, so an idle second watch no longer overwrites it, and the training load, with zeros. Today shows the status under Garmin's own name.
- **Light weights:** strength sets of 1 kg or less showed as 1000 kg or less.
- **Garmin Coach and adaptive plan workouts** are read from the calendar, where Garmin lists them.
- **Personal records** for rides, pool swims and lifts have their name and unit.
- **Fewer requests:** records, thresholds and jet lag trips were fetched on every update instead of every 6 to 24 hours.
- **python-garminconnect 0.3.23:** a network error or a Garmin outage is no longer taken for a refused sign-in or code.
- **Cadence and power** through an activity, and the average cadence of mountain bike rides.
- **Strength progress** on Records: sets, repetitions, volume and heaviest weight per exercise.
- **Health Status** on Today: last night's values against your own normal range.
- **Coming workouts** on Records, with duration and steps for the next 7 days. The data set `planning` is now on by default; if you saved it as off before, switch it on.
- **Move IQ** on Today and Health: activities the watch detected by itself.
- **Connect IQ fields** with an activity: what Connect IQ apps and data fields recorded.

## 0.1.3

**After updating:** nothing to do.

- **Tracks instead of dots up close:** zoomed in to street level (zoom 14 and up), the heat maps on Activities and Records draw your actual tracks in view as thin, see-through lines, so the streets you take most come out darkest. Before, the places of about 100 m the heat map is built from showed as a grid of dots there. Zoomed out, the heat map is as before.

## 0.1.2

**After updating:** nothing to do. Tracks fetched before are mapped for the heat maps in the background right after the start; the maps say "mapping … tracks" until that's done.

- **Heatmap on the Activities map:** Off, 30 days, 90 days, 1 year or All, for the sport picked in the list. It lies under the track of the selected activity, and the choice is remembered. The "Where you've been" map on Records uses the same data.
- **Quick heat maps for years of history:** like the Tesla app, every track is mapped to the places of about 100 m it passed through, and the heat maps count those instead of reading every track.
- **The heat no longer stops at the old edge** of a map that changed size.
- **The day curves fill in alongside the rest:** the history import now takes turns between the data sets fetched per stretch of days, those fetched a day at a time, and the tracks and details of activities. Before, heart rate, stress and Body Battery through the day (and with them the heartbeat count, your average day and when stress hits) waited until every activity's details were in.

## 0.1.1

**After updating:** nothing to do.

- **Gaps are filled:** after the app was off (or Garmin couldn't be reached) for days or weeks, the days in between are fetched. Before, only the last few days were, and the rest stayed missing. Data sets fetched per stretch of days catch up on the next update; those fetched a day at a time (day curves, sleep in detail, steps) catch up in the background before the history goes on further back. Settings shows "catching up" while it runs.
- A stretch of days Garmin refuses is no longer asked for again on every update.
- This works from the first update after installing 0.1.1: a gap from before that isn't noticed.

## 0.1.0

First version.

- **Sign in** to Garmin Connect from the dashboard, with the code Garmin sends when your account uses two-step verification. The password is used once and never stored; the sign-in token stays in the app's own data folder, apart from the database.
- **Your whole history**, fetched once, newest first, in small pieces, back to the day your Garmin account was made. It continues where it was after a restart. After that, the latest days are fetched every 30 minutes (configurable).
- **Data sets to switch on and off** in the configuration: daily summaries, sleep and HRV, activities and their GPS tracks, training, body composition and blood pressure, heart rate/stress/Body Battery through the day, records/badges/gear, and the less common ones: health monitoring (ECG, Health Snapshot, glucose, jet lag, lifestyle), performance metrics, nutrition (Connect+), menstrual cycle, golf, sleep stages through the night, steps per 15 minutes and breathing, and workouts/training plans/races.
- **Today:** the day against your usual, its heart rate, stress and Body Battery curves, last night, the same date in earlier years and a fun fact.
- **Health:** every daily value over any period, per day, week or month, with an Explore chart for anything fetched.
- **Insights:** streaks, a calendar of every day, what goes with a good night, how regular your nights are (social jetlag, sleep debt), days your body looked off, your week, your average day, when stress hits, year over year and personal bests.
- **Activities** with their track on the map, laps, heart rate, pace and elevation through the activity, the weather and strength sets; and **Records**: hours of sport, Eddington numbers, heart rate zones, when you train, a heat map of everywhere you've been, personal records, gear life and badges.
- Every Garmin answer is kept, so later versions can read more out of it without asking Garmin again. CSV exports and a database backup in Settings.
