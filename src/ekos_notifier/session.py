"""Sessions and imaging runs: Standby → Setup → Active → Closed (docs/design.md, "Workflow").

``SessionManager`` is pure logic driven by events and the clock, so a replayed night exercises
the same decisions as a live one. ``handle(event)`` returns the event tagged with its session,
plus any lifecycle events it caused, in order; the store records sessions from those.
``tick(now)`` applies time-based rules and must be called periodically (the service does this;
replay calls it at each event and once at the end).

Two things are tracked apart (decided 2026-12-04, after the first field night):

- **The session** is the night's record, for a rig set up and torn down each night: from Ekos
  connecting to Ekos stopping. ``session.setup``, ``session.started`` (once: the night began
  imaging, which sends "Starting session") and ``session.closed``. A Scheduler stopped and
  started again stays in one session: whether a Stop means "back in a minute" or "packing up"
  can't be told.
- **A run** is imaging in progress: ``run.started`` and ``run.ended``. The session alerts and
  the hourly digest follow runs; the summary and the Flats reminder come when a run ends on its
  own. A session holds one run or several.

Rules:

- **Setup** opens when Ekos or INDI reports a successful connection. Events during setup belong
  to the session they lead into.
- **The session starts** on the Scheduler running (even when it then sleeps until a job is
  ready: "Starting session" marks the start of the night), or with the first run. It can start
  straight from Standby (Ekos Notifier started mid-night).
- **A run starts** when a Scheduler job starts ("Job 'X' is slewing to target."; the line
  "Executing Job" is in KStars's log file but not on D-Bus), the first light frame (a job with
  no slew step, or no Scheduler), or the GUI's Start. A Scheduler that sleeps, or stops with
  nothing to run, makes no run. Flats, darks and bias never start one. A run stays open while
  the Scheduler sleeps between jobs.
- **A run ends** when the Scheduler stops after running (finished or aborted, parked or not),
  or, without the Scheduler, when Capture reports its sequence complete; also when the session
  closes. How the Scheduler stopped is read from what came just before it went idle (seen
  live, KStars 3.8.6, 2026-12-02): ``scheduler_finished`` when a job completed during the run
  ("Job 'X' is complete.", not its stages' "Job 'X' slew is complete."); ``scheduler_stopped``
  when the user stopped it ("… has not been processed upon scheduler stop", or Capture aborted,
  within ``STOP_WINDOW`` before, and no job completed); ``scheduler_no_jobs`` when it stopped
  itself with nothing it could run ("No executable jobs found."; it wins over Capture
  aborting). Anything else stays ``scheduler_finished``. Also ``scheduler_waiting``, when the
  Scheduler says its next job starts on a later night ("Job 'X' scheduled for execution at
  …", followed by "Observatory scheduled for shutdown…" or "Parking the mount until the job is
  ready."): the night's imaging is over, whether the Scheduler then shuts down (and reads idle)
  or sleeps through the day (and reads running; seen on the VM, 2026-12-04). A wait for a job
  later the same night keeps the run open. This is how a permanent observatory's mornings
  work, with no setting for the kind of rig.
- **The session closes** when Ekos stays gone for ``grace`` seconds (a crash or a quick
  reconnect followed by a restart doesn't split the night; the close time is when Ekos went
  away), but not while the Scheduler is still running: its own shutdown can stop Ekos mid-run.
  Ekos going away closes as ``ekos_stopped`` when it was an orderly stop (Ekos logged
  "Disconnecting INDI devices…", or the Scheduler logged it was stopping Ekos, within
  ``ORDERLY_WINDOW`` before; the user's Stop, seen live) and as ``ekos_lost`` otherwise (KStars
  vanished, an error, or idle with no shutdown logged: a crash). Also on the GUI's End, and when
  the night is over (local noon; also how a session left open by a shutdown is tidied up at the
  next start). A session that closes without ever imaging is ``abandoned``. Snapshot readings
  never end a run or close a session.
- Calibration frames taken outside an active session go to the most recent imaging session.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any

from ekos_notifier.events import Event

GRACE = 600.0  # seconds Ekos may be gone before the session closes
ORDERLY_WINDOW = 60.0  # a shutdown logged this soon before Ekos goes idle makes it orderly
SHUTDOWN_LOGS = ("Disconnecting INDI devices", "proceeding to stop Ekos/INDI")
# Scheduler log lines (English: a translated KStars's log is read back into English first).
# "Job 'X' is complete." and nothing longer: the stages log "Job 'X' slew is complete." too.
JOB_COMPLETE = re.compile(r"^Job '[^']*' is complete\.$|^Shutdown complete\.$")
JOB_START = re.compile(r"^Job '[^']*' is slewing to target\.$")
# The Scheduler waiting for its next job ("… Observatory scheduled for shutdown until next job is
# ready." or "… Parking the mount until the job is ready."); the time is Qt's TextDate, which is
# English whatever the language: "Sun Dec 6 18:53:10 2026 UTC-05:00".
NEXT_JOB = re.compile(
    r"^Job '[^']*' scheduled for execution at \w{3} (\w{3}) +(\d{1,2}) (\d\d):(\d\d):(\d\d) (\d{4})"
    r"(?: UTC([+-]\d\d):?(\d\d))?"
)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
USER_STOP_LOGS = ("upon scheduler stop",)
NO_JOBS_LOGS = ("No executable jobs found",)
STOP_WINDOW = 2.0  # seconds: a user's Stop shows this soon before the Scheduler goes idle
# Run ends that send no summary or flats reminder: you stopped Ekos or the Scheduler yourself,
# so you're at the rig (or the app) and know; or the night was over before the run ended (a
# session left open by a shutdown, tidied up at the next start: news a day late helps nobody).
# A crash ("ekos_lost") still gets one.
QUIET_ENDS = {"ekos_stopped", "scheduler_stopped", "night_ended"}
CALIBRATION = {"flat", "dark", "bias"}
SCHEDULER_BUSY = {"startup", "running", "paused", "shutdown", "loading"}
SCHEDULER_DONE = {"idle", "aborted"}
EKOS_KINDS = ("ekos.state", "indi.state", "kstars.vanished", "ekos.log")
RUN_KINDS = ("run.started", "run.ended")


def is_snapshot(data: dict[str, Any]) -> bool:
    """A snapshot reading, which can't mark an end: after a restart mid-run the Scheduler's
    snapshot has read ``idle`` while it was running."""
    return bool(data.get("snapshot"))


def night_of(ts: float) -> str:
    """The local date of the evening a night began: 02:00 on the 17th is the night of the 16th."""
    return (datetime.fromtimestamp(ts) - timedelta(hours=12)).date().isoformat()


def _night_over(night: str, now: float) -> bool:
    """True from local noon the day after the night's evening."""
    noon_after = datetime.fromisoformat(night) + timedelta(days=1, hours=12)
    return datetime.fromtimestamp(now) >= noon_after


def next_job_time(m: re.Match[str]) -> float | None:
    """When the Scheduler's next job starts, from a ``NEXT_JOB`` match (None if unreadable)."""
    mon, day, hh, mm, ss, year, off_h, off_m = m.groups()
    if mon not in MONTHS:
        return None
    try:
        at = datetime(int(year), MONTHS.index(mon) + 1, int(day), int(hh), int(mm), int(ss))
    except ValueError:
        return None
    if off_h is None:  # no offset given: the rig's own time zone
        return at.timestamp()
    sign = -1 if off_h.startswith("-") else 1
    offset = timedelta(hours=int(off_h), minutes=sign * int(off_m))
    return at.replace(tzinfo=timezone(offset)).timestamp()


class SessionManager:
    def __init__(
        self,
        *,
        grace: float = GRACE,
        new_id: Callable[[], str] = lambda: uuid.uuid4().hex,
        open_session: dict[str, Any] | None = None,
        last_imaging_id: str | None = None,
        last_activity: float | None = None,
        ekos_lost: tuple[float, bool] | None = None,
        run_started_at: float | None = None,
    ) -> None:
        self.grace = grace
        self._new_id = new_id
        self.state = "standby"
        self.session_id: str | None = None
        self.night: str | None = None
        self.started = False
        self.running = False  # a run is in progress
        self.run_started_at: float | None = None
        self.last_imaging_id = last_imaging_id
        self._last_activity = last_activity
        self._ekos_lost_at: float | None = None
        self._lost_orderly = False  # Ekos was stopped on purpose, not lost
        self._shutdown_at: float | None = None  # when Ekos last logged an orderly shutdown
        self._scheduler_busy = False  # the Scheduler is running (perhaps asleep, or shutting down)
        self._scheduler_ran = False  # this run is the Scheduler's
        self._job_completed = False  # a Scheduler job completed during this run
        self._stop_logged_at: float | None = None  # last "… upon scheduler stop"
        self._capture_aborted_at: float | None = None
        self._no_jobs_at: float | None = None  # last "No executable jobs found"
        if open_session:  # the service restarted during a session
            self.session_id = open_session["id"]
            self.state = open_session["state"]
            self.night = open_session["night"]
            self.started = open_session.get("started_at") is not None
            if run_started_at is not None:
                self.running, self.run_started_at = True, run_started_at
            if ekos_lost:  # Ekos went away before the restart: keep its time and kind
                self._ekos_lost_at, self._lost_orderly = ekos_lost

    @classmethod
    def resume(cls, store: Any, **kwargs: Any) -> SessionManager:
        """Pick up where the store left off."""
        row = store.open_session()
        last = store.last_imaging_session()
        if row is None:
            return cls(last_imaging_id=last["id"] if last else None, **kwargs)
        return cls(
            open_session=dict(row),
            last_imaging_id=last["id"] if last else None,
            last_activity=store.last_event_ts(row["id"]),
            ekos_lost=cls.ekos_lost_from(store.session_events(row["id"], EKOS_KINDS)),
            run_started_at=cls.run_from(store.session_events(row["id"], RUN_KINDS)),
            **kwargs,
        )

    @staticmethod
    def ekos_lost_from(events: Iterable[Event]) -> tuple[float, bool] | None:
        """(when, orderly) if Ekos was gone at the end of these events (a session's record)."""
        m = SessionManager(open_session={"id": "x", "state": "active", "night": "n"})
        for event in events:
            m._ekos(event)
        return (m._ekos_lost_at, m._lost_orderly) if m._ekos_lost_at is not None else None

    @staticmethod
    def run_from(events: Iterable[Event]) -> float | None:
        """When the session's run in progress started, from its run events; None between runs.

        No run events (none yet, or a session recorded by 0.3.2 and before) is no run: if
        imaging is in fact going on, the next light frame starts one.
        """
        events = list(events)
        return events[-1].ts if events and events[-1].kind == "run.started" else None

    # -- events --------------------------------------------------------------------------

    def handle(self, event: Event) -> list[Event]:
        out = self.tick(event.ts)
        kind, d = event.kind, event.data
        state = d.get("state")
        done: str | None = None  # the run ended, for this reason

        if kind == "ekos.log" and d.get("module") == "Scheduler":
            said = self._scheduler_log(event.ts, str(d.get("text", "")))
            if said == "job_start" and self._scheduler_busy:
                out += self._begin(event.ts, "scheduler")
            elif said == "next_night":
                done = "scheduler_waiting"
        elif kind == "capture.state" and state == "aborted" and not is_snapshot(d):
            self._capture_aborted_at = event.ts  # the Scheduler going idle right after: a Stop

        if kind in EKOS_KINDS:
            opened = self._ekos(event)
            if opened is not None:
                out.append(opened)
        elif kind == "scheduler.state":
            self._scheduler_busy = state in SCHEDULER_BUSY
            if state == "running":
                if not self._scheduler_ran:
                    self._job_completed = False
                self._scheduler_ran = True
                out += self._start_session(event.ts, "scheduler")
            elif state in SCHEDULER_DONE and self._scheduler_ran and not is_snapshot(d):
                done = self._scheduler_end(event.ts) if state == "idle" else "scheduler_aborted"
                if not self.running:  # it slept or had nothing to run: no run to end
                    self._reset_scheduler()
        elif kind == "capture.frame" and d.get("type") == "light":
            out += self._begin(event.ts, "light_frame")
        elif (
            kind == "capture.state"
            and state == "complete"
            and not self._scheduler_busy
            and not is_snapshot(d)
        ):
            done = "sequence_complete"

        if kind in ("capture.frame", "scheduler.state") and state != "idle":
            self._ekos_lost_at = None  # imaging carries on: Ekos is evidently back

        out.append(self._tag(event))
        if self.state != "standby":
            self._last_activity = event.ts

        if done and self.running:
            out.append(self._end_run(event.ts, done))
        return out

    def _scheduler_log(self, ts: float, text: str) -> str | None:
        """Notes what the Scheduler logged; "job_start" when a job starts, "next_night" when it
        waits for a job on a later night."""
        text = text.strip()
        if JOB_START.match(text):
            return "job_start"
        nxt = NEXT_JOB.match(text)
        if nxt:
            at = next_job_time(nxt)
            return "next_night" if at is not None and night_of(at) > night_of(ts) else None
        if JOB_COMPLETE.match(text):
            self._job_completed = True
        elif any(s in text for s in USER_STOP_LOGS):
            self._stop_logged_at = ts
        elif any(s in text for s in NO_JOBS_LOGS):
            self._no_jobs_at = ts
        return None

    def _scheduler_end(self, ts: float) -> str:
        """Why the Scheduler went idle after running (see the module doc)."""

        def recent(at: float | None) -> bool:
            return at is not None and 0 <= ts - at <= STOP_WINDOW

        if self._job_completed:
            return "scheduler_finished"
        if recent(self._stop_logged_at):
            return "scheduler_stopped"
        # Nothing left to run wins over Capture aborting: a job that failed, then no more jobs.
        if recent(self._no_jobs_at):
            return "scheduler_no_jobs"
        if recent(self._capture_aborted_at):
            return "scheduler_stopped"
        return "scheduler_finished"

    def _ekos(self, event: Event) -> Event | None:
        """Ekos coming and going; returns a session.setup event if one opens."""
        kind, d = event.kind, event.data
        state = d.get("state")
        if kind == "ekos.log":
            if any(s in str(d.get("text", "")) for s in SHUTDOWN_LOGS):
                self._shutdown_at = event.ts
        elif kind in ("ekos.state", "indi.state") and state == "success":
            self._ekos_lost_at, self._shutdown_at = None, None
            if self.state == "standby":
                return self._open(event.ts)
        elif (kind in ("ekos.state", "indi.state") and state in ("idle", "error")) or (
            kind == "kstars.vanished"
        ):
            if kind == "kstars.vanished":
                self._scheduler_busy = False  # it went with KStars
            if self.state != "standby" and self._ekos_lost_at is None:
                self._ekos_lost_at = event.ts
                self._lost_orderly = (
                    state != "error"
                    and kind != "kstars.vanished"
                    and self._shutdown_at is not None
                    and event.ts - self._shutdown_at <= ORDERLY_WINDOW
                )
        return None

    def tick(self, now: float) -> list[Event]:
        if self.state == "standby":
            return []
        if (
            self._ekos_lost_at is not None
            and now - self._ekos_lost_at >= self.grace
            and not self._scheduler_busy  # its shutdown stopped Ekos: the run isn't over
        ):
            reason = "ekos_stopped" if self._lost_orderly else "ekos_lost"
            return self._end(now, reason, ended_at=self._ekos_lost_at)
        if self.night and _night_over(self.night, now):
            return self._end(now, "night_ended", ended_at=self._last_activity or now)
        return []

    # -- GUI overrides ---------------------------------------------------------------------

    def start(self, now: float) -> list[Event]:
        return self.tick(now) + self._begin(now, "user")

    def end(self, now: float) -> list[Event]:
        out = self.tick(now)
        if self.state != "standby":
            out += self._end(now, "user")
        return out

    # -- transitions -----------------------------------------------------------------------

    def _open(self, ts: float) -> Event:
        self.state, self.session_id, self.night, self.started = (
            "setup",
            self._new_id(),
            night_of(ts),
            False,
        )
        return self._lifecycle(ts, "session.setup", {})

    def _start_session(self, ts: float, reason: str) -> list[Event]:
        if self.state == "active":
            return []
        if self.state == "standby":
            self.session_id, self.night = self._new_id(), night_of(ts)
        self.state, self.started = "active", True
        self._ekos_lost_at = None
        return [self._lifecycle(ts, "session.started", {"reason": reason})]

    def _begin(self, ts: float, reason: str) -> list[Event]:
        """A run starts, and the session with it if it hasn't already."""
        out = self._start_session(ts, reason)
        if not self.running:
            self.running, self.run_started_at = True, ts
            out.append(self._lifecycle(ts, "run.started", {"reason": reason}))
        return out

    def _end_run(self, ts: float, reason: str, ended_at: float | None = None) -> Event:
        self.running, self.run_started_at = False, None
        self._reset_scheduler()
        return self._lifecycle(ts, "run.ended", {"reason": reason, "ended_at": ended_at or ts})

    def _reset_scheduler(self) -> None:
        self._scheduler_ran = self._job_completed = False
        self._stop_logged_at = self._no_jobs_at = self._capture_aborted_at = None

    def _end(self, ts: float, reason: str, ended_at: float | None = None) -> list[Event]:
        """The session closes, ending its run if one is in progress."""
        out = [self._end_run(ts, reason, ended_at)] if self.running else []
        return [*out, self._close(ts, reason, ended_at)]

    def _close(self, ts: float, reason: str, ended_at: float | None = None) -> Event:
        final = "closed" if self.started else "abandoned"
        event = self._lifecycle(
            ts, "session.closed", {"state": final, "reason": reason, "ended_at": ended_at or ts}
        )
        if self.started:
            self.last_imaging_id = self.session_id
        self.state, self.session_id, self.night, self.started = "standby", None, None, False
        self._ekos_lost_at, self._lost_orderly = None, False
        return event

    def _lifecycle(self, ts: float, kind: str, data: dict[str, Any]) -> Event:
        return Event(ts, kind, {"night": self.night, **data}, "session", self.session_id)

    def _tag(self, event: Event) -> Event:
        session = self.session_id
        if (
            self.state != "active"
            and event.kind == "capture.frame"
            and event.data.get("type") in CALIBRATION
            and self.last_imaging_id
        ):
            session = self.last_imaging_id
        return replace(event, session_id=session)


def run(
    events: Iterable[Event], manager: SessionManager, end: float | None = None
) -> Iterator[Event]:
    """Pass events through the manager; then tick at ``end`` (default: last event + grace), as
    the service's clock would after the recording stops."""
    last = None
    for event in events:
        last = event.ts
        yield from manager.handle(event)
    if end is None and last is not None:
        end = last + manager.grace
    if end is not None:
        yield from manager.tick(end)
