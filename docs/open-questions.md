# Open questions — verify on the StellarMate VM first

Work through these with the INDI simulators and PHD2's simulator camera running.
Record each finding here (tick the box, add a line under it) and update `docs/design.md`
and `CLAUDE.md` if a decision changes.

## Priorities (2026-12-27)

The open items below, in the order to work on them, judged against 1.0 (field-tested on
StellarMate, and Astroberry given a tester; docs complete for what's built; the test matrix in
CI: see the roadmap in `docs/design.md`). First: anything that would leave an imager without
word of a broken night. Then: whether it needs a real night or the VM can do it. Where things
stand after 0.3.4 and two field nights (2026-12-02 and 2026-12-09).

1. **Do next, on the VM.**
   1. Failures before or around a run ("Ekos failures while the Scheduler runs"). A mount
      dropping mid-run is covered now (Mount not responding, #66); still silent: a Scheduler
      startup that fails or hangs (Ekos or INDI won't start, a device won't connect, the unpark
      fails), a job failing past its retries, and a park refused at the Scheduler's shutdown
      (seen 2026-12-09). Record on the VM with things broken one at a time, then one alert for
      "the Scheduler couldn't run its job, and why".
   2. A failed plate solve, live: comes with item 1's recording.
   3. The 1.0 test matrix in CI ("Fixtures to record"): replays for no power box, a weather
      station only, a temperature/humidity sensor only, each preset, a device disconnecting
      mid-night and Ekos's own guider, plus the 2026-12-09 night, scrubbed, as a regression
      fixture.
   4. Guiding lost and clouds, simulated: PHD2's simulator camera has a clouds setting.
2. **Before the next field night (the rig).** Upgrade to 0.3.4. The AM5 on USB, or its WiFi
   checked: its link dropped on 2026-12-05 and 2026-12-09. Pushover again after the quota
   resets on 2027-01-01 (or a new application token). Auto Compute HFR on (still off on
   2026-12-09: the summary's HFR, the Clouds alert's frame check). The battery levels against
   the battery itself. A stretch offline (can also be tried at home).
3. **Before 1.0, needs more real nights.** Clouds on a real cloudy night (the thresholds are
   still guesses; the only real Clouds so far was a false one); the 0.3.4 fixes seen live (no
   flood, Mount not responding); the default dew margin for humid sites.
4. **For the public release (first-run experience elsewhere).** Which session bus Astroberry
   and Raspberry Pi OS use (if wrong, the service sees nothing there); the minimum KStars
   version, stated in the README; installing from PyPI on Raspberry Pi OS and Ubuntu
   (StellarMate's `curl … | sh` worked on Anand's rig).
5. **Low.** The travel-rig gaps (harmless now that tidy-ups send nothing); the KStars segfault
   at the wall-flat step and the Scheduler's guiding-stage timer (KStars bugs, to report
   upstream); the KStars snap (state it's unsupported unless someone asks).

Done since the last list (2026-12-04): the service's own log file (0.3.3); no `rig:` setting
needed, a run ends when the Scheduler waits for a later night (#63); the 2026-12-09 night's
fixes (#64–#66, 0.3.4).

## Field test (0.3, a real rig)

What only a real night can answer, gathered from the items below. For each night note the
date, the rig, the KStars and Ekos Notifier versions, and keep `journalctl --user -u
ekos-notifier` and the alerts that arrived; a recording (`tools/record_night.py`) makes a
problem replayable.

- [x] Install on a stock StellarMate image with `curl … | sh`; `doctor` all ok (the install item
      below). **Done (Anand's rig, by 2026-12-02):** installed with `curl … | sh` on a stock
      StellarMate image, 0.3.2.
- [x] The service sees KStars's session bus after a reboot and login (and on Astroberry, the
      session-bus item below). **StellarMate, yes (2026-12-02/03):** the rig was restarted four
      times (22:02 mid-session, 07:05, 09:41, 18:48) and each time the service started at login
      and found KStars on the bus; the 22:02 one picked up the open session from the store and
      carried on. Astroberry still open.
- [ ] `indi-dump` from the real power box: recognised, or the data for a preset (power box
      presets below). Battery levels match the battery you use. **2026-12-02:** the Pegasus PPBM
      was recognised through the standard power interface (voltage, current, power, outputs,
      dew heaters) and its sensor's temperature and humidity counted over OpenWeatherMap's. The
      battery levels against the battery itself are still to check. **2026-12-09:** the PPBM
      read 11.3–12.1 V all night (mean 11.9 V) and no battery alert was sent; replayed with the
      default AGM levels (low 12.0 V) it raises Battery low, so the rig's own levels decided
      that. Check them against what the battery really does.
- [x] A full Scheduler night: Starting session, the digests, the summary and the flats reminder
      say the right things; no alert you'd call noise. **Done (2026-12-02, see "First field
      night" below):** right apart from the noise found there, now fixed.
- [x] A real failure or two, if the night offers them: clouds (thresholds below), a failed plate
      solve (below), guiding lost, a meridian flip. **2026-12-02:** a meridian flip (01:10,
      no false alarm through PHD2's star losses around it); no real failure yet.
      **2026-12-09 (see "Second field night"):** the mount's link lost mid-run, then a refused
      meridian flip, capture stalled, guiding poor and guiding lost. The symptoms were alerted
      but not the cause (now Mount not responding), and a Clouds bug flooded the notifier.
      Clouds and a failed plate solve, for real, have their own items below.
- [ ] Offline at the site: alerts dropped after 10 minutes, nothing sent late, nothing lost from
      the record.
- [x] The KStars version on the rig, for the minimum-version item below. **3.8.6** (Flatpak),
      PHD2 2.6.14dev1.
- [x] A Weather alert from a real weather device (OpenWeatherMap in rain, or a cloud/rain
      sensor), and whether Ekos parked. **OpenWeatherMap, 2026-12-02:** three Weather alerts,
      all its *forecast* reading (no rain), and Ekos didn't park (whether its Scheduler was
      set to park on weather wasn't checked). The forecast at 1 was noise: see "First field night". A cloud/rain sensor at
      the rig hasn't been seen yet. Seen on the INDI weather simulator (a fixture) and built
      from real property definitions (#54); a real device's Alert hasn't been recorded yet.
      **2026-12-09:** OpenWeatherMap's forecast at 2 again (23:24, 05:04), worded "forecast:
      alert (2)" and marked regional; no Weather alert noise from the forecast at 1. The
      Scheduler didn't act on the 23:24 one; it aborted the job at 05:04, 47 s before the
      second, but logged no reason (more likely its twilight constraint: Twilight coming was at
      04:50).

## Ekos / KStars

- [x] **Does Ekos's D-Bus text follow KStars's language?** **Yes, for log lines** (KStars 3.8.5
      Flatpak, checked against its German catalog, 2026-11-19): Ekos's log is translated with
      KDE i18n, so "Autofocus failed.", "Solver Failed.", "Disconnecting INDI devices..." and
      "Meridian flip inactive (…)" arrive in German. Status codes are numbers in every language.
      Of the sample night's 851 log lines, 335 have a German translation; others ("Capturing
      N-second … image", "Download Time", "exceeded limit") are untranslated in German but may be
      in other languages. Handled by reading the log through KStars's own catalog
      (`ekos_notifier.ekos.translation`). Still to do: a recording with KStars really running in
      German (`LANG=de_DE.UTF-8`) to confirm on the live D-Bus stream.
- [x] Does Ekos expose the polar alignment result over D-Bus, or must it be read from the KStars log?
      **Not exposed (KStars 3.8.5).** No Ekos or INDI interface mentions polar alignment; Align
      offers only plate-solve results (`newSolution`, `getSolutionResult`). Read it from the KStars
      log or the `.analyze` file.
- [x] Verify exact Ekos D-Bus object paths, signal names and payloads against the installed KStars
      (3.8.x): Capture, Guide, Focus, Align, Mount, Scheduler. Save `busctl --user introspect`
      output to `tests/fixtures/dbus/` for the record.
      **Saved to `tests/fixtures/dbus/kstars-3.8.5-flatpak/`** with Ekos running against the
      simulators. The objects are created when Ekos starts: `/KStars/Ekos/{Align,Capture,Focus,
      Guide,Mount,Observatory,OpticalTrain,Scheduler}` and `/KStars/INDI/{GenericDevice,Weather}/N`.
      Interfaces are `org.kde.kstars.Ekos.<Module>`. Useful signals: Capture `captureComplete`,
      `meridianFlipStarted`, `newStatus`; Guide `newAxisSigma`, `newAxisDelta`; Focus `newHFR`;
      Align `newSolution`; Mount `pierSideChanged`, `newParkStatus`, `newMeridianFlipSetup`.
      Mount exposes `altitudeLimits`, `hourAngleLimit`, `hourAngle`, `pierSide`, `parkStatus` as
      properties (enough for the mount-near-limit rule). **Focus has no properties**: state comes
      only from getter methods and signals. Payload contents still need a recorded night.
      **Mount has no `newLog` signal** but has a `logText` property (newest first, each line
      prefixed with an ISO time): the meridian flip's progress and failures ("Meridian flip ready to
      start...", "running...", "completed.", "Meridian flip failed, pier side not changed") are
      only there, so the Ekos adapter polls it every 10 s (seen live on 3.8.5).
- [x] How does Ekos report scheduler start/stop and job transitions (needed for automatic session start)?
      Scheduler has a `status` property (+ `newStatus` signal), `currentJobName`, `currentJobJson`
      and `jsonJobs`. Mapping the status integers to states needs a recorded scheduler run.

## Flatpak (StellarMate Arch-based release)

- [x] Can a host-side process call the Flatpak KStars D-Bus interface (`org.kde.kstars`) on the
      session bus? Try `busctl --user list | grep kstars` and introspecting from the host.
      **Yes (VM, 2026-11-15, Flatpak KStars 3.8.5).** `org.kde.kstars` is on the host user bus
      (`/run/user/1000/bus`); `busctl --user tree` and `get-property … /KStars/Ekos ekosStatus` work.
      With Ekos idle, only `/KStars/Ekos` and `/KStars/Ekos/Scheduler` exist: the Capture, Guide,
      Focus, Align and Mount objects must appear once Ekos starts, so the adapter has to watch for
      objects appearing and disappearing, not introspect once at startup.
- [x] Where does Flatpak KStars keep its data? Expect `~/.var/app/org.kde.kstars/...`. Find the
      `.analyze` files and logs; Ekos Notifier must search both native and Flatpak paths, and
      `doctor` must report which it found.
      **`~/.var/app/org.kde.kstars/data/kstars/`** (has `analyze/`, `logs/`, `astrometry/`);
      config in `~/.var/app/org.kde.kstars/config/kstars`. A stale `~/.local/share/kstars/` with
      an empty `logs/` also exists on the VM, so "directory exists" isn't enough: prefer the path
      matching the running KStars (Flatpak vs native), then the most recently written.
- [x] Are PHD2 (TCP 4400) and the INDI server (TCP 7624) reachable on localhost when they run as Flatpaks?
      **INDI: yes.** In local mode, Ekos starts the INDI server *bundled in the KStars Flatpak*
      (`/app/bin/indiserver`, libindi 2.2.5), not the host's native libindi, and it listens on
      host port 7624. The Flatpak has `shared=network` and `sockets=session-bus`, which is why
      both D-Bus and the port work from the host. `doctor` should check these permissions, since
      a future Flatpak that tightens them would break Ekos Notifier. PHD2 is native here, so its
      Flatpak case is untested.
      **Native case verified (VM, 2026-11-15):** `indiserver` with the five simulators answers
      `getProperties` on 7624 (84 vectors, 5 devices); PHD2 2.6.14 on 4400 sends `Version`
      (MsgVersion 1) and `AppState` on connect and answers `get_app_state`, even with no
      equipment profile. Both listen on `0.0.0.0` with no authentication, so they're open to the
      LAN. Ekos Notifier's clients should connect to localhost, and the docs shouldn't suggest
      opening these ports further.
- [x] Are PHD2 and INDI Flatpaks too, or native packages? Record versions.
      **On the VM:** PHD2 2.6.14 is native. A native `libindi 2.2.5` is installed, but Ekos uses
      the copy bundled in the KStars Flatpak (also 2.2.5) — see above.
- [ ] Confirm Ekos Notifier installs and runs on the host from a plain venv (`install.sh`;
      StellarMate images ship no pipx and no pacman repositories, so pipx is out).
      Host Python is 3.14.7 with `venv` and `ensurepip` in the base `python` package; a venv
      install (the dev checkout), tests, the CLI and the systemd service work, `dbus-fast`
      included. Still to try: a fresh venv from PyPI on a stock StellarMate image, and the same
      on Raspberry Pi OS (needs `python3-venv`) and Ubuntu. Run `curl … | sh` (the latest PyPI
      release) on a real rig (StellarMate, then Astroberry) and record what it says. CI covers it
      on Ubuntu only.

## Other platforms (Astroberry, Raspberry Pi OS, Ubuntu, AstroArch)

- [ ] **Which session bus can the service see?** The systemd user service reaches KStars only if
      KStars uses the systemd user bus (`/run/user/<uid>/bus`). True on the VM. On desktops that
      start a private bus per session (`dbus-launch`, e.g. some VNC setups as on Astroberry's
      XFCE/web desktop) it won't be. Check on Astroberry OS v3 and Raspberry Pi OS. Fallback
      design: find the running `kstars` process and read `DBUS_SESSION_BUS_ADDRESS` from its
      `/proc/<pid>/environ` (same user, so readable).
- [x] **Boot without login:** `Linger=no` on the VM, so a user service starts at login. That's
      how StellarMate runs KStars itself (`org.kde.kstars.service`, a user unit wanted by
      `graphical-session.target`), so Ekos Notifier's unit (wanted by `default.target`) shares its
      lifetime. `install-service` tells the user how to enable lingering rather than doing it.
- [x] **PHD2's connect burst and event stream** (2.6.14; M 31 and IC 410 recordings, live VM
      2026-11-17): on connect PHD2 sends `Version`, then replays its current state
      (`LockPositionSet`, `StarSelected`, `CalibrationComplete`, `StartGuiding` as they apply) and
      ends with `AppState`. `AppState` is never sent again, so a client tracks the state from the
      events. While guiding, one `GuideStep` per guide exposure (2,595 in 53 min; 18,626 in the
      IC 410 night). Ekos pauses PHD2 for flats (`Paused`/`Resumed`) and stops it for the
      meridian flip, then recalibrates. When the Scheduler disconnects INDI, PHD2 raises `Alert`
      warnings "INDI camera disconnected" and "INDI mount was disconnected". Not yet seen live:
      `StarLost`, `CalibrationFailed`, a failed `SettleDone`. Ekos dithered in the M 31 run
      ("PHD2: Dithering successful" in its log) but PHD2 sent no `GuidingDithered`; the decoder
      follows PHD2's documented fields for these.
- [x] **Which guider Ekos uses, and PHD2's host and port** (KStars 3.8.5 Flatpak, 2026-11-17):
      each Ekos profile has its own guider, in `userdb.sqlite` table `profile` (`guidertype` 0
      internal, 1 PHD2, 2 lin_guider; `guiderhost`, `guiderport`). The selected profile is
      `kstarsrc` `[Ekos] profile` (default "Simulators"). Starting Ekos with an internal-guider
      profile rewrote `kstarsrc` at once: `profile=` and `[Guide] GuiderType=1` were both removed
      (KDE drops values equal to the default), so Ekos copies the profile's guider into the Guide
      module's global `GuiderType`/`PHD2Host`/`PHD2Port` at start, internal included. Ekos has no
      D-Bus property for the current profile; the Guide module's `guider` property is the ST4
      device ("Telescope Simulator"), not the guider type. The Flatpak reads
      `~/.var/app/org.kde.kstars/config/kstarsrc` and `…/data/kstars/userdb.sqlite`; an old
      native `~/.config/kstarsrc` on the VM is stale. Ekos Notifier reads both the profile and the
      Guide setting through the running process's environment and `/proc/<pid>/root`; "not PHD2"
      needs both to agree.
- [x] **What a guiding failure looks like** (live, VM, 2026-11-17, PHD2, manual capture): with
      the guide camera disconnected, in the same second Ekos's Guide went `aborted`, Capture
      logged "Autoguiding stopped. Aborting..." and went `aborted`, and PHD2 went `stopped`. So
      without the Scheduler, Ekos aborts the capture *because* guiding stopped; the guiding rule
      tells this from the user stopping capture by event order. Before that, the simulator mount
      wasn't tracking (Ekos `Mount.status` idle the whole time, nothing had slewed it), and PHD2
      repeatedly lost the star ("Star lost - low mass") and warned "not able to make sufficient
      corrections in RA"; a mount that isn't tracking is now reported in the alert rather than
      treated as a planned pause.
- [x] **Ekos's guide RMS is in arcseconds** (`Guide.newAxisSigma`): checked live against PHD2's
      own guide steps × its pixel scale (3.09″/px). DEC agreed (5.9″ Ekos vs 6.3″ PHD2 over the
      same 10 min); RA was 17″ vs 23″ while drifting badly, consistent with Ekos using a moving
      window. The RMS restarts from 0 when guiding restarts.
- [x] **Ekos's guide-deviation limit** is per sequence job (`.esq` `<GuideDeviation
      enabled='false'>2`; default `kstarsrc` `[Capture] GuideDeviation` 2″, `GuideDeviationReps`
      3 samples). Capture's D-Bus interface can set it (`setMaximumGuidingDeviation`) but not
      read it. When enforced, Ekos logs "Guiding deviation %1 exceeded limit value of %2 arcsecs
      for %4 consecutive samples, suspending exposure…", "…is still higher than limit value of %2
      arcsecs" and "…is now lower than limit value of %2 arcsecs, resuming exposure" (strings
      from the KStars 3.8.5 binary, confirmed live below). These are translated in other
      languages.
- [x] **What a user's own Capture Stop logs** (live 2026-11-17): only "[CCD Simulator] Camera
      capture stopped", then `aborted`. An Ekos abort adds its reason first ("Autoguiding stopped.
      Aborting...", "Autofocus failed. Aborting exposure..."). A failed *focus* exposure made Ekos
      report Capture `aborted` while it was idle.
- [x] **Ekos's guide-deviation limit, live** (0.5″ limit): Ekos suspended the exposure at
      "Guiding deviation 3.791 exceeded limit value of 0.5 arcsecs for 3 consecutive samples",
      but logged "still higher than" / "now lower than limit value of **2** arcsecs" and resumed
      under 2″, a separate resume limit (default 2″). It then tripped again within seconds; no
      60 s exposure finished for six minutes. Changing the limit in the GUI also wrote
      `[Capture] GuideDeviation=0.5` and `EnforceGuideDeviation=true` to `kstarsrc`.
- [x] **A failed autofocus on KStars 3.8.5 ends `aborted`, not `failed`** (live): each attempt
      logs "Autofocus failed, moving back to initial focus position N", Ekos logs "Restarting
      autofocus process..." and starts again (a new `in_progress`, no `aborted` between), and
      when it gives up it reports `aborted` once. A run whose retry succeeds reports `complete`.
- [x] **Stopping Ekos makes PHD2 warn** "INDI mount was disconnected" and "INDI camera
      disconnected" in the same second as "Disconnecting INDI devices...", just before INDI
      reports idle.
- [x] **INDI host and port:** read from the active Ekos profile (`userdb.sqlite` `profile`
      `host`/`port`; on the VM both are empty for local mode, meaning localhost:7624), the same
      way as the guider settings. Config can override them.
- [ ] **Minimum KStars version:** Seen: 3.8.2 (Astroberry OS v3.1), 3.8.3 (StellarMate 2.2.0),
      3.8.5 (VM), 3.8.6 (StellarMate rig, 2026-12-02). Distro repos (Debian/Ubuntu universe) lag further behind. Pick a floor (3.8 is
      the likely answer), and save D-Bus introspection fixtures for each version in the range.
- [ ] **KStars snap** (snapcraft `kstars`): data path and D-Bus name under snap confinement are
      unknown. Support it or state that it's unsupported.

## Devices and presets

- [ ] INDI property names for each power box preset, starting with Anand's own power box
      (needs `indi-dump` output from the real rig). **Partly answered:** libindi 2.x has a
      standard `INDI::PowerInterface` (`DRIVER_INTERFACE` bit 18; `POWER_SENSORS`
      `SENSOR_VOLTAGE`/`SENSOR_CURRENT`/`SENSOR_POWER`, `POWER_CHANNELS`/`POWER_CURRENTS`/
      `POWER_LABELS` with elements `POWER_CHANNEL_n`, and `DEW_*` alike), checked with a test
      driver on libindi 2.2.5; 15 drivers on the VM use it (Pegasus, SVBONY, Terrans, …).
      **Real box (2026-11-20, issue #47):** an SVBONY SV241 Pro (`indi_svbony_powerbox` 1.0,
      interface 294912 = power + aux) reported voltage, current, power and its outputs through
      the standard interface, recognised with no preset. Its temperature/humidity sensor is the
      driver's own `WEATHER_SV_SENSORS`, now a driver preset. Still open: a live night's stream
      from it, and which libindi release first shipped the interface (older drivers need config
      mappings).
- [x] Which INDI weather simulator properties exist, to build the "weather station only" fixture.
      **Only after the device is connected.** Before that, every device shows just CONNECTION,
      DRIVER_INFO and housekeeping, so Ekos Notifier (observe-only) sees no metrics until Ekos connects
      the equipment. Capability detection must re-run when devices connect, not once at startup.
      Connected, the readings are `WEATHER_PARAMETERS` with elements `WEATHER_FORECAST`,
      `WEATHER_TEMPERATURE`, `WEATHER_HUMIDITY`, `WEATHER_WIND_SPEED`, `WEATHER_WIND_GUST`,
      `WEATHER_RAIN_HOUR`. No dew point, so `env.dewpoint` is derived (Magnus), as designed.
      **Heuristic trap:** the vectors named `WEATHER_TEMPERATURE` and `WEATHER_HUMIDITY` hold
      *thresholds* (`MIN_OK`, `MAX_OK`, `PERC_WARN`, `ALERT_TYPE`), not readings, and
      `WEATHER_CONTROL` (simulator knobs: Temperature, Humidity, …) also matches by name.
      Detection must match element names within value vectors, skip threshold/limit vectors, and
      prefer presets. These three vectors should be negative cases in the detection tests.

## Defaults and packaging

- [ ] Default dew margin for humid sites (2 °C vs wider).
- [x] PyPI name: `ekos-notifier`, CLI `ekos-notifier` (renamed from `ekos-towncrier`/`town-crier`,
      2026-11-17).

## Fixtures to record

- [ ] **The 1.0 test matrix in CI** (`docs/design.md`, "Test matrix"): simulation replays for
      no power box, a weather station only, a temperature/humidity sensor only, each preset, a
      device disconnecting mid-night, Ekos's internal guider instead of PHD2, and Flatpak
      StellarMate. CI runs the tests on Python 3.10–3.14 today, with three replay fixtures (the
      M 31 sample night, the German-language failures, weather rain) and four INDI captures;
      the rest are to record on the VM.
- [ ] **The 2026-12-09 night as a regression fixture**, scrubbed (site, hostname): the mount
      dropping mid-run (#66), the star running off (#65) and the Clouds flip-flop (#64). The
      database and KStars log were collected; the tests rebuild its sequences by hand for now.

- [x] One full simulated night (setup → scheduler session → flip → park) recorded as a replay
      fixture for CI and for "simulate a night".
      **Not yet (2026-11-15).** `tools/record_night.py` (recorder) and `tools/sim_night.py`
      (scenario) work. Six attempts reached setup (autofocus OK, PHD2 calibration and guiding OK)
      but never captured a frame under the Scheduler. The blocker in the last run: after an Ekos
      restart, the Ekos Guide module silently ignores `guide()`, both from D-Bus and from the
      Scheduler's Guide step (status stays 0, nothing logged), even after
      `disconnectGuider`/`connectGuider`. Next try: restart KStars itself before recording, or drop
      the Guide step from the job and let the scenario run guiding itself. Partial recordings are
      kept off-repo for reference.
      **Nearly (2026-11-16).** With KStars freshly started and its simulation clock running
      (KStars had been launched with `--paused`; whether that caused the stall is unconfirmed),
      the Scheduler's Guide step worked. A manually built Scheduler job (IC 410, narrowband 300 s +
      LRGB 120 s, then flats) ran 21:34–03:39: slew → autofocus → plate solve → guiding → capture
      → meridian flip (01:41, guiding recalibrated and settled in under 2 min) → R/G/B panel
      flats. KStars then segfaulted (see below), so there is no clean job end or park. The
      scrubbed recording (21:39–03:46 +03, 9.4 MB) is kept off-repo until we decide how to store
      fixtures.
      **Done (2026-11-16, short run).** Scheduler job "M 31", sequence `LRGBSHO_Short_nowall`
      (12 × 60 s each of Hα/OIII/SII, 20 × 10 s each of LRGB, 4 × 1 s panel flats per filter),
      recorded from before the Scheduler started (times EST): start 20:54 → slew → autofocus →
      plate solve → guiding 20:56 → meridian flip 21:27:52–21:28:24 → post-flip re-solve and PHD2
      recalibration (guiding settled 21:29:41) → lights done 21:48 → panel flats, no wall slew →
      "Job 'M 31' is complete" 21:49:17 → "No pre-shutdown tasks, proceeding to stop Ekos/INDI"
      → INDI disconnected, Ekos stopped 21:49:21. No crash. **The mount was never parked**: the
      Scheduler's shutdown doesn't park when the shutdown procedure is off, so the fixture ends
      in the "Ekos stopped with the mount unparked" Emergency case. Scrubbed: 1.6 MB, 140 frames,
      kept off-repo with the IC 410 one until the storage decision.
- [x] **How to store fixtures.** The short run is 1.6 MB, the IC 410 night 9.4 MB (gzipped),
      mostly high-rate mount position vectors. **Decided (2026-11-16):** the short run is
      committed unthinned (now shipped as the sample night,
      `src/ekos_notifier/samples/sim-m31-scheduler-kstars-3.8.5-flatpak.ndjson.gz`);
      the IC 410 night goes on a GitHub release, not in the repository.

## Ekos behaviour found while recording (KStars 3.8.5)

These change how the Ekos adapter and alert rules must work.

- [x] **Focus signals carry the optical train.** `newStatus` payload is `[[state], "Primary"]`;
      `newHFR` is `[hfr, position, ?, "Primary"]` with `hfr = -1` meaning no stars found. States
      seen: 5 = running, 1 = complete, 3 = failed. (Per the KStars source 2 = failed and
      3 = aborted; the D-Bus recording of 2026-11-16 confirms only 1 and 5. The third `newHFR`
      argument is true during autofocus. Names used by the adapter: `src/ekos_notifier/ekos/states.py`.) Focus methods (`start`, `status`, `abort`)
      all take the train name.
- [x] **Ekos retries a failed autofocus by itself** ("Restarting autofocus process…"), emitting
      status 3 for each attempt. The "autofocus failed: 2 consecutive failures" rule must count
      Ekos's retry loop as one attempt, or it will fire on the first real failure.
- [x] **`Scheduler.loadScheduler` needs a plain local path.** A `file://` URL returns false even
      though the argument is annotated as a QUrl.
- [x] **The Scheduler's startup/shutdown procedures are global settings**, not per file. They can
      reference devices absent from the current profile (here a Dust Cover Simulator from another
      profile), and then the job aborts before it starts. `doctor` could flag this.
- [x] **When the Scheduler finishes or aborts by itself, it stops Ekos and disconnects INDI**,
      even with the shutdown procedure disabled and the mount unparked. A manual `Scheduler.stop()`
      does not. On a real rig that leaves the mount tracking with nothing watching it, and Ekos
      Notifier loses the mount's properties. **Emergency rule "Ekos stopped with the mount unparked"
      adopted (2026-11-16)** and added to `design.md`.
- [x] **A run's end, as Ekos reports it** (M 31 replay and a live run, 2026-11-17): Capture
      `complete` (19), then INDI and Ekos idle, then Scheduler `idle`, within 4 s. Capture reports
      `complete` once for a manual sequence queue. The session now closes on Scheduler idle or
      aborted after running, or on Capture complete when the Scheduler isn't running.
- [x] **The Scheduler's snapshot can read `idle` mid-run.** After a service restart at 20:11 the
      `Scheduler.status` read gave `idle`; the `running` signal came 4 s later. Snapshots are not
      trusted to end a session.
- [ ] **KStars 3.8.5 (Flatpak) segfaults at the wall-flat step**, reproduced twice (19:08 and
      03:40 +03 on 2026-11-16) with identical backtraces in Qt widget painting. Both times it came
      right after the R/G/B flats, when the next flat job (Hα, the only one with `SkyFlat=true`)
      slewed to the wall position again ("Slew to wall position complete, tracking stopped"); the
      log ends there and the crash follows 70–85 s later. Guess (unconfirmed): a light-source
      prompt dialog. Both times the INDI server outlived KStars, leaving the mount **unparked
      with nothing watching it**: the Emergency rule's case, reached by a crash. Avoided by
      removing the hidden wall pre-action (next item); no crash in the short run. To report
      upstream, reproduce with the KStars debug extension for a symbolised backtrace.
- [x] **Light jobs carry a hidden "Goto Wall" pre-action that Ekos applies at the flats.** In a
      saved `.esq`, every light job had `<PreAction><Type>3</Type><Az>0</Az><Alt>90</Alt>` and
      `<SkyFlat>true</SkyFlat>`; flat jobs had `<Type>1</Type>` and no Az/Alt. `PreAction` looks
      like bit flags (1 = none, 2 = goto wall; inferred from which jobs carry Az/Alt, not checked
      against the source). The GUI disables the Calibration button on light jobs, so this can't
      be seen or cleared there, yet the IC 410 run slewed to the wall at the first flat. With
      the light jobs edited by hand to `Type 1`, no Az/Alt and `SkyFlat=false`, the short run's
      flats used the panel with no slew. Worth reporting upstream with the crash.
- [x] **The Scheduler's normal end stops Ekos without parking** ("No pre-shutdown tasks,
      proceeding to stop Ekos/INDI"; 21:49 EST in the short run). Confirms the item above on a
      clean, crash-free run.
- [x] **Post-flip recalibration logs an error, then recovers**: "Post meridian flip calibration
      error. Restarting..." 0.2 s after PHD2 cleared its calibration, then a normal calibration
      and "Post meridian flip calibration completed successfully". Intent-aware rules must not
      alert on it.
- [x] **Ekos disables the meridian flip during polar alignment** ("Meridian flip set inactive
      during polar alignment", re-activated when it finishes). Not a fault.
- [x] **The Scheduler logs each job stage as a readable line** ("Job 'X' is slewing to target",
      "… is focusing", "… guiding is in progress", "… capture is in progress"), plus per-filter
      progress and a time-to-complete estimate. A simpler source for job progress than mapping
      the `status` integers; worth checking whether the same strings reach D-Bus (`newLog`).
- [x] **A manual autofocus failure ran three attempts**, the third logged as both "aborted" and
      "failed", and Capture then aborted its exposure ("Autofocus failed. Aborting exposure").
      Confirms the retry-loop note above; the rule must also not count "aborted" twice.
- [ ] **Clouds on a real night.** The Clouds alert's thresholds (guide SNR falling by half for
      2 min; frames losing half their stars) are guesses: neither simulator clouds over by itself.
      Record a night with passing cloud and check when it fires and clears, and whether thin
      cloud or the moon rising trips it. PHD2's simulator camera has a clouds setting that could
      exercise the guide-star path before that.
      **2026-12-09:** the first real Clouds was false: the unguided mount ran into its limit and
      the guide star trailed off the frame, its SNR from 490 to 32 (#65, fixed in 0.3.4: a star
      more than 20 px off its lock position isn't judged). The same alert then raised and
      cleared three times a second all night (#64, fixed). A real cloudy night is still to see.
- [x] **`captureComplete` reports `hfr = -1` and `starCount = 0` for every light frame**, with
      stars plainly present (guiding and plate solving worked). Find out whether Capture only
      measures HFR when an option is on; the session summary's median HFR depends on it.
      **Answered (2026-12-03):** it does. KStars measures a captured frame only with **Auto
      Compute HFR** on (`kstarsrc` `[FITSViewer] AutoHFR`, default false in `kstars.kcfg`;
      KStars itself logs 'The "Auto Compute HFR" option in the KStars FITS options menu is not
      set' in its Analyze tab). Off on the VM and on the rig (all 106 lights −1, and −1 in the
      `.analyze` file too). `doctor` now warns; Ekos Notifier doesn't change it. Still to see:
      a night with it on, for the summary's HFR and the Clouds alert's frame check.
- [x] **Ekos state codes checked against a recording.** Each D-Bus `newStatus` in the M 31 run
      was matched to the state name KStars logged at the same moment; the confirmed codes are
      listed in `src/ekos_notifier/ekos/states.py` (`VERIFIED`). `Capture.meridianFlipStarted` exists
      in the introspection but wasn't emitted during the flip: the flip shows as Capture state 18
      and a `pierSideChanged`.
- [x] **The Flatpak KStars process reports a sandbox-only bus address** (`unix:path=/run/flatpak/bus`
      in `/proc/<pid>/environ`), so the "read it from the kstars process" fallback only helps for
      native KStars. The adapter tries each candidate by connecting, which weeds it out.
- [x] **Ekos module objects don't exist while Ekos is stopped**: `Properties.Get` on
      `/KStars/Ekos/Mount` returns `org.freedesktop.DBus.Error.UnknownObject`. `/KStars/Ekos` and
      `/KStars/Ekos/Scheduler` always exist.
- [x] **Verbose logging floods the INDI stream** with driver debug messages (`[DEBUG]`,
      `[SCOPE]`, `[ALIGNMENT]`: ~60 % of the records in a recording). The INDI adapter should ignore them;
      `scrub_replay.py` now drops them from fixtures.
- [x] **A slew to the zenith (e.g. for flats) has a declination equal to the site latitude**, so the
      latitude leaks into INDI messages as `dd:mm:ss`. `scrub_replay.py` now scrubs sexagesimal
      forms too.
- [ ] **A failed plate solve, live.** The Plate solve failed alert follows Align's states and its
      failure lines as found in KStars 3.8.5's strings ("Solver Failed.", "Solver timed out after
      %1 seconds."); only successful solves have been recorded. Record one (e.g. a 1 s solver
      timeout on the simulators) to confirm whether a failed run ends `failed` or `aborted`.
- [ ] **Scheduler guiding-stage timeout fired 1 s after the stage began**, ~300 s after a previous
      (stopped) job's guiding stage. Possibly a timer not reset on `stop()`. Unconfirmed.

## First field night (2026-12-02, Anand's rig)

StellarMate (Flatpak KStars 3.8.6), Ekos Notifier 0.3.2 installed with `curl … | sh`; QHY
Minicam 8, AM5, Pegasus PPBM, FocusLynx, WandererCover, OpenWeatherMap; PHD2 2.6.14dev1. IC 410
with the Scheduler, 22:26–04:00: 106 lights (4 h 50 min), 150 panel flats, a meridian flip at
01:10, then the Scheduler's shutdown parked the mount and stopped Ekos. Before that, four runs
the user stopped and one the Scheduler stopped itself. 31 alerts; the database, KStars logs and
`.analyze` files were collected after the night (the journal hadn't survived reboots).

- [x] **The user's Scheduler Stop read as "the Scheduler finished".** Five sessions closed with
      a summary (two with a Flats reminder) where none was wanted: 19:59 and 20:04 (Stop while
      the Scheduler slept until the target rose; "Job 'IC 410' has not been processed upon
      scheduler stop, marking aborted."), 21:04 and 22:24 (Stop mid-exposure: Capture went
      `aborted` 2 ms before the Scheduler went idle, no Scheduler line), and 20:05 (the
      Scheduler stopped itself 1 s after starting: "No executable jobs found. Stopping
      scheduler."; the job's sequence file was unreadable). The real finish at 04:00 came after
      "Job 'IC 410' is complete." and "Shutdown complete.". "Scheduler is stopping…" is in
      KStars's log only, not on D-Bus. **Fixed:** the session manager tells finished, stopped by
      you and nothing to run apart (design, "Closed"); replayed from the stored night, only the
      04:00 session sends a summary. A Starting session still goes out for the 20:05 kind (next
      item).
- [x] **What a session is, over a night (decided and built, 2026-12-04).** At 19:57 the
      Scheduler started and slept until 20:17 for IC 410 to rise (its status reads `running`
      while it sleeps; only its log says "Sleeping until observation job IC 410 is ready at
      …"). The session and its Starting session began at 19:57, and each Stop and restart of
      the Scheduler made a new session: six that night. The design contradicted itself here: "one
      session = one night" (`CLAUDE.md`, design "Workflow") against "a later run the same night
      starts a new session" (design, "Closed"), which the code followed. Whether a Stop means
      "back in a minute" or "packing up" can't be known, so the session follows what can be
      observed. Decided (Anand), for a rig set up and torn down each night:
      - **Starting session stays at the Scheduler's start**, even when it then sleeps: it marks
        the start of the night for the user. Once per session.
      - **The summary follows imaging ending without you**, not the session record closing: the
        Scheduler finishing its jobs, a manual sequence completing, or KStars crashing; not your
        own Stop of the Scheduler or Ekos (you're at the rig). The summary you want is the one
        waiting when you wake up, before you tear down.
      - **A summary can come more than once a night**, when a new Scheduler run (or
        sequence) starts after one ended on its own. Each covers the session so far.
      - **A session tidied up on a later night sends no summary.** A session left open
        (the rig shut down or lost power before it closed) is closed at the next start as
        `night_ended`, at its last activity; that sent a summary the next evening (the
        late-alert limit doesn't apply, since the summary was raised at the tidy-up). It closes
        quietly now.
      - **The session record runs from Ekos starting to Ekos stopping**, an Ekos stop ending it
        only when the Scheduler isn't still running (its shutdown can stop Ekos mid-run); the
        existing 10-minute grace and the noon close stay. Fits the rig set up and torn down each
        night, by hand or with the Scheduler. A permanent observatory is a separate item below.
      - **The night's record is split from the imaging run.** `session.started` and
        `session.closed` meant both "the night in the database" and "imaging in progress", which
        turns the alerts and the hourly digest on and off and sends the summary. With a session
        lasting the night, those part: the digest and session alerts would run on after the
        Scheduler finished, and the summary would wait for the record to close. So the session
        manager emits two pairs: `session.started`/`session.closed` for the record (the store,
        Starting session once per session) and `run.started`/`run.ended` for imaging (the alert
        rules and digest through `SessionRule`, guiding, the summary and the Flats reminder;
        `run.ended` says how imaging ended).
      - **A run starts when a Scheduler job starts, not when the Scheduler does.** The
        Scheduler reads `running` while it sleeps until a job is ready, so runs (alerts, digest)
        began at 19:57 with nothing imaging. A run now starts on "Job 'X' is slewing to
        target." (or the first light frame: a job with no slew step, or no Scheduler), so the
        slew, focus, plate solve and guiding at a job's start are watched, and the sleep isn't.
        KStars's log file has "Executing Job" a second earlier, but it isn't on D-Bus; in the
        stored nights (this one and the VM's), the slew line came at every job start, within
        about 20 s of the Scheduler starting, and never during a sleep. Starting session stays
        at the Scheduler's start. A run stays open while the Scheduler sleeps between jobs (not
        yet seen: two targets, or a job waiting for the next night). Replayed on this night: one
        session (19:14–04:10), one Starting session (19:57), three runs (20:06 and 22:00
        stopped by you, 22:26 finished; the two sleeps and the empty 20:05 start made none),
        one summary at 04:00 (126 lights, 5 h 50 min), digests only while imaging.
- [ ] **Ekos failures while the Scheduler runs (next).** Anand, 2026-12-04: "an important
      thing for an imager to know: the Scheduler tried to run a job, but something at the
      equipment level prevented it". Before a job's slew, the Scheduler's startup (start Ekos
      and INDI, connect devices, unpark the mount, open the cap) runs with no run in progress,
      so a failure there is silent: the Scheduler gives up, and we only see it go idle. To find
      out: what the Scheduler logs when startup fails (Ekos or INDI won't start, a device won't
      connect, unpark fails, the cap won't open) and when a job fails or is aborted mid-way
      (slew, focus, plate solve or guiding failing past its retries), from the VM's simulators
      with devices switched off; then an alert for "the Scheduler couldn't run its job, and
      why", whether or not a run is in progress.
      **Seen on the VM (2026-12-04):** with the unpark task queue set as the *pre*-startup task
      (it runs before Ekos and INDI, so the mount isn't there yet), the Scheduler logged
      "Executing pre-startup tasks from …startup.kstarsqueue..." and then nothing for 30
      minutes, reading `running` throughout, until stopped. Ekos Notifier said nothing.
      **Seen in the field (2026-12-09, #66):** the AM5's WiFi link dropped at 23:39 and never
      came back. The meridian flip was refused, the mount tracked into its limit, and the
      dawn park failed ("TELESCOPE_PARK was refused by the device"). Now **Mount not
      responding**, from Ekos's mount status in error. Still to do: failures before a run
      (startup, unpark) and a failed park at the Scheduler's shutdown.
- [x] **A setting for the kind of rig (`rig: travel | permanent`): not needed.** The proposal
      was one policy per kind of rig, waiting for a recording of a permanent observatory.
      **Recorded on the VM (2026-12-04, KStars 3.8.6, simulators, the sky clock at 60×):** one
      target with the twilight constraint, repeating until terminated, over three nights.
      - **Preemptive shutdown on** (KStars's default, with "stop Ekos after shutdown"): at dawn
        "Job 'NGC 188' is aborted.", then "Job 'NGC 188' scheduled for execution at Sat Dec 5
        18:53:23 2026 UTC-05:00. Observatory scheduled for shutdown until next job is ready.",
        the pre-shutdown queue parked the mount, "INDI devices disconnected.", "Ekos stopped.",
        "Shutdown complete.", and the Scheduler read **idle** all day. In the evening: "Scheduler
        is awake.", "Resetting startup state.", "Scheduler started.", Ekos started, the slew.
        The travel logic already did the right thing: a summary at dawn, the session closed
        (`ekos_stopped`) 10 minutes after Ekos stopped, and in the evening a new session with
        its Starting session.
      - **Preemptive shutdown off:** at dawn "Job 'NGC 188' scheduled for execution at Sun Dec 6
        18:53:10 2026 UTC-05:00. Parking the mount until the job is ready.", the mount parked,
        and the Scheduler stayed **running** all day with Ekos up. In the evening: "Scheduler is
        awake. Jobs shall be started when ready...", "Mount is parked, adding unpark task before
        slewing.", the slew. The run never ended: no summary, and the hourly digest carried on
        through the day ("21:00 — All's well" while parked).
      **Fixed, for every rig:** a run ends (`scheduler_waiting`) when the Scheduler says its next
      job starts on a later night (the time in "Job 'X' scheduled for execution at …", Qt's
      English TextDate, read with its UTC offset; `night_of` puts 02:00 with the evening
      before). Both dawns send their summary at once; a wait for a job later the same night
      keeps the run open. With preemptive shutdown off, the session then closes quietly at noon
      and the next evening's slew starts a new one. Not seen yet: preemptive shutdown with
      "stop Ekos" off (it should read idle with Ekos up, the run ended at dawn, the session
      closed at noon). Also seen: each morning's summary came with a Flats reminder; a
      permanent observatory with a flats library may want it off (a `messages:` switch
      already exists for the reminder).
      **Method, for next time:** KStars's sky clock (`/KStars/SimClock setClockScale`) drives the
      Scheduler: its sleep timers are divided by the clock's scale, so a day's sleep at 60×
      takes 13 real minutes. Ekos switches KStars back to real-time mode each time it starts
      (`clock_realtime`), so turn it off (`setToggleableActionState`) and set the scale again
      after each Ekos start; `setLocalTime` jumps are undone the same way.
- [ ] **Travel-rig gaps (low).** Shutting the computer down within the 10-minute grace leaves
      the session open; it's closed quietly at the next start. A Scheduler shutdown that parks
      without stopping Ekos leaves the session open until you stop Ekos or noon. Harmless now
      that tidy-ups send nothing; the cost is a session closed late.
- [x] **OpenWeatherMap's forecast at 1 was a High alert, four times in a clear night.** Its
      `WEATHER_FORECAST` light goes to Alert at 1 and at 2 (seen in the stored `weather.status`
      events), so 0 → 1 → 0 sent Weather alert / Weather OK pairs worded "Weather 1".
      **Fixed:** worded as "forecast: warning (1)"/"alert (2)"; a regional forecast at 1 is a
      Normal Regional forecast in the digest. What OpenWeatherMap's 1 and 2 stand for (cloud?
      rain?) isn't confirmed from the driver source.
- [x] **PHD2 star-lost bursts weren't clouds.** 175 star-lost events, in three bursts: around
      the meridian flip (00:50–01:10) and while the flat panel was lit (03:50–03:59), plus
      between runs. No Clouds or Guiding lost alert fired, which was right.
- [x] **Power dips under load:** the PPBM read 10.4–10.9 V for a second or two during slews
      (11.7–12.0 V otherwise); no battery alert, as designed. The summary's "lowest battery"
      reports the dip.
- [x] **A KStars restart mid-session (22:01):** KStars vanished and came back within 6 s, the
      service restarted at 22:02, picked up the open session, and the
      mount (unparked throughout) was watched again within 2 min, so no Emergency: right.
- [x] **Smaller ones, fixed:** flats got the last guide RMS (lights only now, none after guiding
      stops); a FocusLynx's second channel (no probe) and the focuser simulator sent 0.0 °C at
      connect (a placeholder now); one Starting session (20:00) was dropped after 2 min of failed
      delivery and the outbox kept only "not delivered" (the last error is kept now).
- [x] **The rig's journal doesn't survive a reboot**: `journalctl --user` on the rig began at
      the last boot (journald in memory only, it seems). **Fixed:** the service keeps its own
      log file next to the database (`ekos-notifier.log`, rotated at 1 MB, five kept) as well
      as the journal, rather than changing StellarMate's journald settings.
- [x] **Why the 20:00 Starting session failed to send** is unknown (journal lost). Watch for it
      on the next night: the outbox keeps the error, and the log file keeps the warning.
      **Not seen again (2026-12-09):** Starting session and everything else went at the first
      try until the flood; the few connection errors that night were Pushover refusing during
      it. Closed unless it comes back.

## Second field night (2026-12-09, Anand's rig)

StellarMate (Flatpak KStars 3.8.6), Ekos Notifier 0.3.3, PHD2 2.6.14; same rig as the first
night (ZWO AM5 on WiFi). IC 410 with the Scheduler: session 20:48, runs 20:48 (you stopped it)
and 20:57 until you stopped Ekos at 06:58. The database, KStars logs and `.analyze` file were
collected after the night, with the service's journal for the whole night.

- [x] **The mount's WiFi link dropped mid-run and never came back (#66).** 23:39 "Serial read
      error: Timeout", "Error reading RA/DEC", then "Broken pipe" about 75,000 times until
      morning. Ekos's mount status went `error`, flapping error/idle/tracking every few seconds
      until 23:45, then stayed `error`. Guide corrections stopped reaching the mount (the star
      sat 24 px off lock), the flip due at 23:46 was refused every second ("No meridian flip:
      mount not tracking, current state: Error"), the mount tracked into its limit at 00:50,
      and the shutdown's park at 05:10 was refused ("TELESCOPE_PARK was refused by the
      device"). Alerts sent: Capture stalled (23:48), Guiding poor (00:03), Guiding lost
      (00:55), the symptoms only. **Fixed (0.3.4):** Mount not responding; replayed, 23:41.
      The same mount was in error from 21:13 on 2026-12-05 too.
- [x] **Clouds flip-flopped all night and used up Pushover's month (#64).** From 00:52 the
      rule raised and cleared on every event: 68,772 of each. About 10,100 were delivered
      before Pushover answered 429 at 02:33, and each refusal was retried (about 36,000 more
      attempts). Lost with them: five hourly digests, Twilight coming, the 05:04 Weather alert,
      Capture running again. **Fixed (0.3.4):** the rule itself; at most one alert from a rule
      per 10 min and 20 an hour (Emergencies apart); a 429 pauses that notifier for an hour;
      the digest counts repeats.
- [x] **The first Clouds was the mount, not the sky (#65).** **Fixed (0.3.4)**, see "Clouds on
      a real night".
- [x] **Meridian flip overdue stayed silent:** it watches for a mount still tracking past the
      flip, and the mount read `error`. Mount not responding covers it now.
- [ ] **The refused park at the Scheduler's shutdown was silent** (05:10, "Pre-shutdown queue
      failed: … was refused by the device (Alert)"; "Failure action: Aborting entire queue").
      No alert for a mount left unparked at dawn while Ekos still runs; part of "Ekos failures
      while the Scheduler runs".
- [x] **No summary in the morning:** you stopped Ekos at 06:58, which ends quietly by design.
      With 0.3.4 (#63) the Scheduler's "Job 'IC 410' scheduled for execution at Thu Dec 10
      19:46:01 2026" at 05:04 ends the run and sends the summary then (replayed).
- [x] **`notify_expire_minutes` on the rig is 2** ("not delivered within 2 min"), not the
      default 10: your choice, noted so a 2-minute drop isn't read as a bug.

## Simulator setup for development

- PHD2 needs its **own** camera: add `Guide Simulator` as the guider in the Ekos profile and pick
  it in PHD2. Sharing `CCD Simulator` with Ekos makes exposures collide (focus loses its stars,
  PHD2 times out). The CCD Simulator's secondary guide chip rendered no stars.
- Set simulated seeing to 8″ (`CCD Simulator.SIM_FOCUSING.SIM_SEEING` and
  `Focuser Simulator.SEEING_SETTINGS`). At the default 3.5″, in-focus stars are about 1 px on this
  train (3.1″/px) and Ekos rejects them, so autofocus fails near best focus.
