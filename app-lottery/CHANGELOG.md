# Changelog

## 0.2.7

**After updating:** nothing to do.

- **Finds the MQTT broker later too:** the app asked Home Assistant for the broker only when it started. Was the broker not running yet, or did its login change afterwards, then the app never connected and every miner's entities stayed unavailable until you restarted it. It now keeps looking, every 30 seconds.
- **Turning the Mining switch on:** a paused miner is resumed, also after a long pause, and gets one restart if it has no hash rate after 2 minutes. A miner that isn't paused but doesn't hash either is restarted right away.

## 0.2.6

**After updating:** nothing to do. Automations and the GoodWe app keep using the Mining switch as they do now.

- **Restart after a long pause:** some miners don't mine again when they are resumed after a long pause. Turning the Mining switch on after a pause of more than an hour now restarts the miner instead.
- **Every resume is checked:** a miner without a hash rate 2 minutes after a resume gets one restart, with a line under what happened.

## 0.2.5

**After updating:** reload the Lottery page once.

- **NO POOL:** a miner that runs but can't reach its pool (your node or stratum server down) now says so: **NO POOL** instead of MINING, a notice on the Draw page, and on the miner's page which pool and since when. NerdQAxe and NerdOS report it themselves; for AxeOS miners like the Lucky Miner, which don't, the app watches the jobs coming from the pool: none since the start, or none for 5 minutes while mining, means the pool is lost. The **Pool connected** entity now works for AxeOS miners too.
- **Same pool as fallback:** when the fallback pool is the primary pool again, the miner is no longer shown as on its fallback, and the "On the fallback pool" line is left out of what happened.

## 0.2.4

**After updating:** nothing to do.

- **A paused NerdOS miner stays paused on screen:** NerdOS says whether it is paused only in its v2 dashboard, the largest request. On a weak Wi-Fi link that request fails now and then, and the miner then showed as mining, so its Mining switch flipped back to on seconds after it was turned off. The last known pause state is now kept until the dashboard answers again.

## 0.2.3

- **No more shutdowns instead of pauses (NerdOS):** NerdOS says it can pause only in its v2 dashboard. When that one request failed in the poll before a switch-off, the app took the miner for the C++ firmware and shut it down instead of pausing it, which only a restart undoes. NerdOS is now also recognised by its version, so the switch always pauses it.

## 0.2.2

- **Mining switch on a shut down NerdOS miner:** NerdOS only resumes from a pause. A miner that was shut down (by its shutdown action, or from the display) refused the resume, so turning the switch on did nothing and it stayed idle. The switch now restarts it, as it does on the C++ NerdQAxe firmware.

## 0.2.1

**After updating:** reload the Lottery page once.

- **Efficiency chart:** a miner's history chart has an **Efficiency** option next to Hash rate, Temperature and Power, in J/TH. Minutes with a pause in them are left out, since their power has no hashes to go with it.
- **Is the pool paying you? (NerdOS):** a **Payout** tile on the miner page shows NerdOS's coinbase check: whether the block the pool hands out pays your address (and, in extended mode, keeps its fee under your limit), how many times it was checked, and your share of the reward. A failing check, or a pool the miner cut off for it, also shows under **What happened**. When the check is off, the tile says where to turn it on.
- **Pool ping** has its own tile: the round trip to the pool and the share of pings lost, in amber when it's slow or lossy. It was a footnote under Pool difficulty.

## 0.2.0

**After updating:** reload the Lottery page once.

- **NerdOS, the NerdQAxe's new Rust firmware:** the app tells it apart from the C++ NerdQAxe firmware and from AxeOS, and shows which one a miner runs under **Details**.
  - Its Mining switch pauses and resumes in place, without the restart the C++ firmware needs.
  - Its Firmware entity follows [shufps/nerd-os-rs](https://github.com/shufps/nerd-os-rs), counting its pre-releases while it has no stable release.
- **Live log:** **Open** under **Live log** on a miner's page shows the miner's own log lines as they happen, coloured by level, with a filter. It works with AxeOS and both NerdQAxe lines.
  - A miner sends its log to one listener at a time: opening it here closes it in the miner's own web page, and the other way round.
  - The app connects only while the log is open, and only through the sidebar.

## 0.1.3

**After updating:** reload the Lottery page once.

- **The hash rate charts are up to the last reading:** the overview and the miner pages show the readings since the last stored minute and refresh with every update (every 5 seconds), so a fresh start, a pause or a jump shows at once instead of a minute later.
- **Several miners, one unbroken chart:** the miners are read at different moments; a line now keeps its value between two of its own readings instead of breaking at the other miners' readings. A longer silence still shows as a gap.
- Short ranges label the time axis in seconds.

## 0.1.2

**After updating:** nothing to do.

- The history chart follows the miner: it ends on the live reading, and an open page shows a pause or a resume within seconds instead of a minute or more later.

## 0.1.1

**After updating:** nothing to do.

- Miners that don't answer share one short line on the Draw page; hover a name for the error.
- The app no longer calls itself unofficial.

## 0.1.0

The first version.

- **The draw:** your odds of a block this block, today and this year, and how long a block takes on average, for all miners together. Your best share against what a block needs, the prize (reward plus recent fees), what a day of tickets costs, luck, and the chance of a new best today.
- **A page per miner:** hash rate and its averages, its own odds, power, temperatures, fan, frequency, shares, error rate, pool, Wi-Fi, every ASIC, the history over 24 hours to 30 days with the paused stretches, its best shares and what happened.
- **Kept by the app:** the work done, the energy, every new best share of a session, a summary per day, and the events, which the miners forget when they restart.
- **MQTT:** each miner as a device with the Bitaxe integration's sensors under the same names, a Mining switch, a Restart button and a Firmware entity, plus a Lottery device with the totals. It replaces the Bitaxe integration.
- Works with AxeOS and its forks: Bitaxe, NerdQAxe, Lucky Miner and others. Pauses in place where the firmware can; on the NerdQAxe by shutting the ASICs down and restarting to resume.
