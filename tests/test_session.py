import itertools
from datetime import datetime

import pytest

from ekos_notifier import replay, session
from ekos_notifier.events import Event
from ekos_notifier.samples import SAMPLE_NIGHT
from ekos_notifier.session import SessionManager, night_of
from ekos_notifier.store import Store

FIXTURE = SAMPLE_NIGHT
EVENING = datetime(2026, 11, 16, 21, 0).timestamp()


def manager(**kw):
    ids = (f"s{n}" for n in itertools.count(1))
    return SessionManager(new_id=lambda: next(ids), **kw)


def ev(offset, kind, **data):
    return Event(EVENING + offset, kind, data)


def slew(offset, target="IC 410"):
    """A Scheduler job starting: what starts its run."""
    return ev(offset, "ekos.log", module="Scheduler", text=f"Job '{target}' is slewing to target.")


def feed(m, *events):
    out = []
    for e in events:
        out += m.handle(e)
    return out


def lifecycle(out):
    return [
        (e.kind, e.session_id, e.data.get("reason"), e.data.get("state"))
        for e in out
        if e.kind.startswith("session.")
    ]


def runs(out):
    return [(e.kind, e.session_id, e.data.get("reason")) for e in out if e.kind.startswith("run.")]


def test_night_of():
    assert night_of(datetime(2026, 11, 17, 2, 0).timestamp()) == "2026-11-16"
    assert night_of(datetime(2026, 11, 16, 21, 0).timestamp()) == "2026-11-16"
    assert night_of(datetime(2026, 11, 17, 13, 0).timestamp()) == "2026-11-17"


def test_setup_then_scheduler_then_finish_parked_or_not():
    m = manager()
    out = feed(
        m,
        ev(0, "ekos.state", state="success"),
        ev(60, "focus.state", state="complete"),
        ev(120, "scheduler.state", state="running"),
        slew(125),
        ev(130, "capture.frame", type="light"),
        ev(890, "capture.state", state="complete"),  # one of the Scheduler's jobs: not the end
        ev(900, "scheduler.state", state="idle"),
    )
    assert lifecycle(out) == [
        ("session.setup", "s1", None, None),
        ("session.started", "s1", "scheduler", None),
    ]
    assert runs(out) == [
        ("run.started", "s1", "scheduler"),
        ("run.ended", "s1", "scheduler_finished"),
    ]
    # Setup events belong to the session they led into.
    assert {e.session_id for e in out} == {"s1"}
    # The run is over; the session stays open until Ekos stops.
    assert (m.state, m.running) == ("active", False)


def test_scheduler_abort_closes_too():
    m = manager()
    out = feed(
        m,
        ev(0, "scheduler.state", state="running"),
        slew(5),
        ev(9, "scheduler.state", state="aborted"),
    )
    assert runs(out)[-1] == ("run.ended", "s1", "scheduler_aborted")


def test_manual_sequence_complete_closes():
    m = manager()
    out = feed(
        m,
        ev(0, "capture.frame", type="light"),
        ev(60, "capture.state", state="complete", snapshot=True),  # a reading, not an end
        ev(70, "capture.frame", type="light"),
        ev(80, "capture.state", state="complete"),
    )
    assert lifecycle(out) == [("session.started", "s1", "light_frame", None)]
    assert runs(out) == [
        ("run.started", "s1", "light_frame"),
        ("run.ended", "s1", "sequence_complete"),
    ]


def test_scheduler_snapshot_reading_idle_mid_run_is_not_the_end():
    # Seen live: after a service restart the snapshot said idle while the Scheduler ran.
    m = manager()
    out = feed(
        m,
        ev(0, "scheduler.state", state="running"),
        ev(60, "scheduler.state", state="idle", snapshot=True),
        ev(64, "scheduler.state", state="running"),
    )
    assert lifecycle(out) == [("session.started", "s1", "scheduler", None)]


def test_light_frame_starts_a_session_from_standby_but_flats_dont():
    m = manager()
    out = feed(m, ev(0, "capture.frame", type="flat"), ev(10, "capture.frame", type="light"))
    assert out[0].session_id is None
    assert lifecycle(out) == [("session.started", "s1", "light_frame", None)]
    assert out[-1].session_id == "s1"


def test_ekos_crash_and_restart_within_grace_keeps_the_session():
    m = manager(grace=600)
    out = feed(
        m,
        ev(0, "scheduler.state", state="running"),
        ev(100, "kstars.vanished"),
        ev(400, "ekos.state", state="success"),
        ev(500, "capture.frame", type="light"),
        ev(2000, "capture.frame", type="light"),
    )
    assert lifecycle(out) == [("session.started", "s1", "scheduler", None)]
    assert out[-1].session_id == "s1"


def test_ekos_gone_past_grace_closes_at_the_time_it_went():
    m = manager(grace=600)
    out = feed(m, ev(0, "capture.frame", type="light"), ev(100, "ekos.state", state="idle"))
    out += m.tick(EVENING + 699)
    assert lifecycle(out) == [("session.started", "s1", "light_frame", None)]
    out += m.tick(EVENING + 700)
    ended, closed = out[-2:]
    assert (ended.kind, ended.data["reason"], ended.data["ended_at"]) == (
        "run.ended",
        "ekos_lost",  # no shutdown logged: a crash
        EVENING + 100,
    )
    assert (closed.kind, closed.data["reason"], closed.data["ended_at"]) == (
        "session.closed",
        "ekos_lost",
        EVENING + 100,
    )


def test_setup_without_imaging_is_abandoned():
    m = manager(grace=60)
    out = feed(m, ev(0, "indi.state", state="success"), ev(10, "indi.state", state="idle"))
    out += m.tick(EVENING + 100)
    assert lifecycle(out)[-1] == ("session.closed", "s1", "ekos_lost", "abandoned")


def test_calibration_after_close_goes_to_last_imaging_session():
    m = manager(grace=60)
    out = feed(
        m,
        ev(0, "capture.frame", type="light"),
        ev(10, "ekos.state", state="idle"),
        ev(200, "ekos.state", state="success"),  # opens a new setup session (s2)
        ev(210, "capture.frame", type="flat"),
        ev(220, "focus.state", state="complete"),
    )
    assert out[-2].kind == "capture.frame" and out[-2].session_id == "s1"
    assert out[-1].session_id == "s2"


def test_gui_start_and_end():
    m = manager()
    out = m.start(EVENING) + m.end(EVENING + 60)
    assert lifecycle(out) == [
        ("session.started", "s1", "user", None),
        ("session.closed", "s1", "user", "closed"),
    ]
    assert m.end(EVENING + 70) == []


def test_night_over_closes_at_last_activity():
    m = manager()
    feed(m, ev(0, "scheduler.state", state="running"), ev(3600, "guide.rms", ra=0.4, dec=0.3))
    next_noon = datetime(2026, 11, 17, 12, 0).timestamp()
    assert m.tick(next_noon - 1) == []
    closed = m.tick(next_noon)[0]
    assert (closed.data["reason"], closed.data["ended_at"]) == ("night_ended", EVENING + 3600)


def test_resume_after_service_restart(tmp_path):
    store = Store(tmp_path / "tc.db")
    m = manager()
    store.append(
        feed(m, ev(0, "ekos.state", state="success"), ev(10, "scheduler.state", state="running"))
    )
    m2 = SessionManager.resume(store)
    assert (m2.state, m2.session_id, m2.started) == ("active", "s1", True)
    out = feed(m2, ev(20, "capture.frame", type="light"))
    assert out[-1].session_id == "s1" and lifecycle(out) == []
    store.close()


@pytest.fixture(scope="module")
def m31():
    _, records = replay.read(FIXTURE)
    return list(session.run(replay.events(records), manager()))


def test_m31_is_one_run_ended_when_the_scheduler_finished_and_closed_when_ekos_stopped(m31):
    life = [e for e in m31 if e.kind.startswith(("session.", "run."))]
    assert [(e.kind, e.data.get("reason")) for e in life] == [
        ("session.started", "scheduler"),
        ("run.started", "scheduler"),
        ("run.ended", "scheduler_finished"),
        ("session.closed", "ekos_stopped"),  # the Scheduler's shutdown stopped Ekos
    ]
    started, _run, ended, closed = life
    sched_idle = next(e for e in m31 if e.kind == "scheduler.state" and e.data["state"] == "idle")
    assert ended.ts == ended.data["ended_at"] == sched_idle.ts
    # Ekos stopped (INDI first) before the Scheduler went idle; the session's end is then.
    indi_idle = next(e for e in m31 if e.kind == "indi.state" and e.data["state"] == "idle")
    assert closed.data["ended_at"] == indi_idle.ts < sched_idle.ts
    frames = [e for e in m31 if e.kind == "capture.frame"]
    assert len(frames) == 140 and {f.session_id for f in frames} == {started.session_id}
    # Before the Scheduler started, Ekos Notifier was in standby.
    assert all(e.session_id is None for e in m31 if e.ts < started.ts)


def test_m31_session_row_in_the_store(tmp_path, m31):
    store = Store(tmp_path / "tc.db")
    store.append(m31)
    (row,) = store.sessions()
    assert (row["state"], row["start_reason"], row["end_reason"]) == (
        "closed",
        "scheduler",
        "ekos_stopped",
    )
    assert row["night"] == "2026-11-16"
    assert len(list(store.frames(row["id"]))) == 140
    assert store.open_session() is None
    store.close()


def test_your_own_ekos_stop_closes_quietly_and_a_crash_does_not():
    # Seen live: Stop in Ekos logs "Disconnecting INDI devices..." before INDI and Ekos go idle.
    m = manager(grace=600)
    out = feed(
        m,
        ev(0, "capture.frame", type="light"),
        ev(100, "ekos.log", module="Ekos", text="Disconnecting INDI devices..."),
        ev(100, "indi.state", state="idle"),
        ev(102, "ekos.state", state="idle"),
    )
    out += m.tick(EVENING + 700)
    assert lifecycle(out)[-1] == ("session.closed", "s1", "ekos_stopped", "closed")
    assert out[-1].data["ended_at"] == EVENING + 100

    m = manager(grace=600)
    out = feed(m, ev(0, "capture.frame", type="light"), ev(100, "kstars.vanished"))
    out += m.tick(EVENING + 700)
    assert lifecycle(out)[-1] == ("session.closed", "s1", "ekos_lost", "closed")


def test_a_shutdown_logged_long_before_doesnt_make_a_crash_orderly():
    m = manager(grace=600)
    out = feed(
        m,
        ev(0, "ekos.log", module="Ekos", text="Disconnecting INDI devices..."),
        ev(10, "ekos.state", state="success"),
        ev(20, "capture.frame", type="light"),
        ev(5000, "ekos.state", state="idle"),
    )
    out += m.tick(EVENING + 5700)
    assert lifecycle(out)[-1][2] == "ekos_lost"


def test_resume_keeps_when_and_how_ekos_went(tmp_path):
    store = Store(tmp_path / "tc.db")
    m = manager()
    store.append(
        feed(
            m,
            ev(0, "capture.frame", type="light", filter="Ha", exposure=300.0),
            ev(100, "ekos.log", module="Ekos", text="Disconnecting INDI devices..."),
            ev(100, "indi.state", state="idle"),
        )
    )
    m2 = SessionManager.resume(store)  # the service restarted at 100 + something
    out = m2.tick(EVENING + 700)
    assert lifecycle(out) == [("session.closed", "s1", "ekos_stopped", "closed")]
    assert out[0].data["ended_at"] == EVENING + 100  # not the restart time
    store.close()


# How the Scheduler stopped, from what came just before it went idle (seen live, 2026-12-02).


def sched_log(offset, text):
    return ev(offset, "ekos.log", module="Scheduler", text=text)


def scheduler_run(*between):
    m = manager()
    return runs(
        feed(
            m,
            ev(0, "scheduler.state", state="running"),
            slew(50),
            sched_log(100, "Job 'IC 410' slew is complete."),  # a stage, not the job
            sched_log(200, "Job 'IC 410' focusing train 'Primary' is complete."),
            *between,
            ev(1000, "scheduler.state", state="idle"),
        )
    )[-1][2]


def test_your_scheduler_stop_is_told_apart_from_a_finish():
    assert scheduler_run(ev(999.998, "capture.state", state="aborted")) == "scheduler_stopped"
    stop_log = "Job 'IC 410' has not been processed upon scheduler stop, marking aborted."
    assert scheduler_run(sched_log(999.999, stop_log)) == "scheduler_stopped"
    assert scheduler_run(sched_log(990, "Job 'IC 410' is complete.")) == "scheduler_finished"
    # Finished, then the shutdown (park, cap) takes a while: still finished.
    assert (
        scheduler_run(
            sched_log(500, "Job 'IC 410' is complete."),
            ev(999.9, "capture.state", state="aborted"),
        )
        == "scheduler_finished"
    )
    # A capture abort long before isn't a Stop.
    assert scheduler_run(ev(900, "capture.state", state="aborted")) == "scheduler_finished"


def test_the_scheduler_stopping_with_nothing_to_run():
    no_jobs = sched_log(999.99, "No executable jobs found. Stopping scheduler.")
    assert scheduler_run(no_jobs) == "scheduler_no_jobs"
    # A job that failed, then nothing left to run: not your Stop.
    assert (
        scheduler_run(ev(999.98, "capture.state", state="aborted"), no_jobs) == "scheduler_no_jobs"
    )


def test_a_stop_in_one_run_doesnt_leak_into_the_next():
    m = manager()
    out = feed(
        m,
        ev(0, "scheduler.state", state="running"),
        slew(1),
        ev(99.99, "capture.state", state="aborted"),
        ev(100, "scheduler.state", state="idle"),
        ev(101, "scheduler.state", state="running"),
        slew(102, "M 31"),
        sched_log(500, "Job 'M 31' is complete."),
        ev(501, "scheduler.state", state="idle"),
    )
    assert [r for k, _s, r in runs(out) if k == "run.ended"] == [
        "scheduler_stopped",
        "scheduler_finished",
    ]
    assert lifecycle(out) == [("session.started", "s1", "scheduler", None)]  # one session


# One session for the night, runs inside it (decided 2026-12-04, after the first field night).

STOPPED = "Job 'IC 410' has not been processed upon scheduler stop, marking aborted."
SLEEPING = "Sleeping until observation job IC 410 is ready at Wed Dec 2 20:17:47 2026 UTC-05:00"


def test_stopping_and_restarting_the_scheduler_stays_one_session():
    # The first field night (2026-12-02): started, slept until the target rose, stopped; again;
    # then a run you stopped, a run that finished. One session, one Starting session.
    m = manager()
    out = feed(
        m,
        ev(0, "ekos.state", state="success"),
        ev(100, "scheduler.state", state="running"),
        sched_log(102, SLEEPING),
        sched_log(220, STOPPED),
        ev(220, "scheduler.state", state="idle"),
        ev(400, "scheduler.state", state="running"),
        slew(405),
        ev(600, "capture.frame", type="light"),
        ev(3999.99, "capture.state", state="aborted"),
        ev(4000, "scheduler.state", state="idle"),
        ev(5000, "scheduler.state", state="running"),
        slew(5005),
        ev(5600, "capture.frame", type="light"),
        sched_log(9000, "Job 'IC 410' is complete."),
        ev(9001, "scheduler.state", state="idle"),
    )
    assert lifecycle(out) == [
        ("session.setup", "s1", None, None),
        ("session.started", "s1", "scheduler", None),
    ]
    # The first start only slept: no run, so no alerts or digest while nothing happened.
    assert runs(out) == [
        ("run.started", "s1", "scheduler"),
        ("run.ended", "s1", "scheduler_stopped"),
        ("run.started", "s1", "scheduler"),
        ("run.ended", "s1", "scheduler_finished"),
    ]
    assert out[[e.kind for e in out].index("run.started")].ts == EVENING + 405


def test_ekos_stopped_by_the_running_scheduler_keeps_the_session():
    # Its shutdown can stop Ekos mid-run (until the next job): not the end of the night. The
    # session closes once the Scheduler stops too, at the time Ekos went.
    m = manager(grace=600)
    out = feed(
        m,
        ev(0, "scheduler.state", state="running"),
        slew(5),
        ev(100, "capture.frame", type="light"),
        sched_log(200, "No pre-shutdown tasks, proceeding to stop Ekos/INDI."),
        ev(201, "indi.state", state="idle"),
    )
    out += m.tick(EVENING + 5000)
    assert runs(out) == [("run.started", "s1", "scheduler")] and m.state == "active"
    out += feed(m, ev(5001, "scheduler.state", state="idle"))
    out += m.tick(EVENING + 5010)
    assert lifecycle(out)[-1] == ("session.closed", "s1", "ekos_stopped", "closed")
    assert out[-1].data["ended_at"] == EVENING + 201


def test_the_night_ending_ends_the_run_then_the_session():
    m = manager()
    feed(
        m,
        ev(0, "scheduler.state", state="running"),
        slew(5),
        ev(3600, "guide.rms", ra=0.4, dec=0.3),
    )
    out = m.tick(datetime(2026, 11, 17, 12, 0).timestamp())
    assert [(e.kind, e.data["reason"]) for e in out] == [
        ("run.ended", "night_ended"),
        ("session.closed", "night_ended"),
    ]


@pytest.mark.parametrize(
    "events, running, since",
    [
        # Stopped mid-run.
        ([ev(10, "scheduler.state", state="running"), slew(12)], True, EVENING + 12),
        # The Scheduler started but is asleep until its job is ready: no run yet.
        ([ev(10, "scheduler.state", state="running")], False, None),
        # Stopped between runs: the alerts and digest stay off until the next.
        (
            [
                ev(10, "scheduler.state", state="running"),
                slew(12),
                ev(20, "scheduler.state", state="idle"),
            ],
            False,
            None,
        ),
    ],
)
def test_resume_knows_whether_a_run_was_in_progress(tmp_path, events, running, since):
    store = Store(tmp_path / "tc.db")
    store.append(feed(manager(), ev(0, "ekos.state", state="success"), *events))
    m = SessionManager.resume(store)
    assert (m.state, m.running, m.run_started_at) == ("active", running, since)
    store.close()


def test_resume_of_a_session_recorded_before_runs_were():
    # 0.3.2 and before: no run events. No run until the next light frame starts one.
    assert SessionManager.run_from([]) is None
    m = manager(open_session={"id": "s1", "state": "active", "night": night_of(EVENING)})
    assert runs(feed(m, ev(0, "capture.frame", type="light"))) == [
        ("run.started", "s1", "light_frame")
    ]


def test_a_scheduler_that_only_sleeps_or_has_nothing_to_run_makes_no_run():
    # The Scheduler started: Starting session goes out (the night has begun), but nothing images.
    m = manager()
    out = feed(
        m,
        ev(0, "scheduler.state", state="running"),
        sched_log(2, SLEEPING),
        sched_log(120, STOPPED),
        ev(120, "scheduler.state", state="idle"),
        ev(130, "scheduler.state", state="running"),
        sched_log(131, "No executable jobs found. Stopping scheduler."),
        ev(131, "scheduler.state", state="idle"),
    )
    assert lifecycle(out) == [("session.started", "s1", "scheduler", None)]
    assert runs(out) == []
    # A stage's line isn't a job starting; nor is a slew line with the Scheduler idle.
    out = feed(m, sched_log(200, "Job 'IC 410' slew is complete."), slew(201))
    assert runs(out) == []


def test_a_job_without_a_slew_step_starts_its_run_on_the_first_light_frame():
    m = manager()
    out = feed(
        m,
        ev(0, "scheduler.state", state="running"),
        ev(300, "capture.frame", type="light"),
        sched_log(900, "Job 'IC 410' is complete."),
        ev(901, "scheduler.state", state="idle"),
    )
    assert runs(out) == [
        ("run.started", "s1", "light_frame"),
        ("run.ended", "s1", "scheduler_finished"),
    ]


# The Scheduler waiting for a later night: a permanent observatory's morning (seen on the VM,
# KStars 3.8.6, 2026-12-04). EVENING is 21:00 on 2026-11-16; the times below are UTC-05:00.

SHUTDOWN_UNTIL = (
    "Job 'NGC 188' scheduled for execution at {when} UTC-05:00. Observatory scheduled for "
    "shutdown until next job is ready."
)
PARK_UNTIL = (
    "Job 'NGC 188' scheduled for execution at {when} UTC-05:00. Parking the mount until the job "
    "is ready."
)


def dawn(m, text, at="Tue Nov 17 18:53:23 2026"):
    """Imaging through the night, then the Scheduler's dawn line at 05:03 (8 h 03 min in)."""
    dawn_offset = 8 * 3600 + 3 * 60
    return feed(
        m,
        ev(0, "scheduler.state", state="running"),
        slew(5),
        ev(60, "capture.frame", type="light"),
        sched_log(dawn_offset - 60, "Job 'NGC 188' is aborted."),
        sched_log(dawn_offset, text.format(when=at)),
    )


def test_a_scheduler_shutting_down_until_the_next_night_ends_the_run():
    m = manager()
    out = dawn(m, SHUTDOWN_UNTIL)
    assert runs(out)[-1] == ("run.ended", "s1", "scheduler_waiting")
    # Then the shutdown: park, Ekos stopped, "Shutdown complete.", idle. Nothing more to end.
    out = feed(m, sched_log(8 * 3600 + 400, "Shutdown complete."))
    out += feed(m, ev(8 * 3600 + 401, "scheduler.state", state="idle"))
    assert runs(out) == []
    # Ekos stopped by the shutdown closes the session after the grace (seen on the VM); the
    # evening's wake starts the next one, with its own Starting session.
    out = feed(
        m,
        sched_log(8 * 3600 + 390, "Disconnecting INDI devices..."),
        ev(8 * 3600 + 395, "ekos.state", state="idle"),
    )
    out += m.tick(EVENING + 8 * 3600 + 395 + session.GRACE)
    assert lifecycle(out) == [("session.closed", "s1", "ekos_stopped", "closed")]
    out = feed(m, ev(22 * 3600, "scheduler.state", state="running"), slew(22 * 3600 + 5))
    assert lifecycle(out) == [("session.started", "s2", "scheduler", None)]
    assert runs(out) == [("run.started", "s2", "scheduler")]


def test_a_scheduler_parked_through_the_day_ends_the_run_too():
    # Preemptive shutdown off: it parks and sleeps, still "running", Ekos still up.
    m = manager()
    out = dawn(m, PARK_UNTIL)
    assert runs(out)[-1] == ("run.ended", "s1", "scheduler_waiting")
    assert m.state == "active" and not m.running
    # The session closes quietly at noon; tonight's first slew starts the next one.
    noon = datetime(2026, 11, 17, 12, 0).timestamp()
    closed = m.tick(noon)
    assert lifecycle(closed) == [("session.closed", "s1", "night_ended", "closed")]
    out = feed(m, slew(22 * 3600 + 5))
    assert lifecycle(out) == [("session.started", "s2", "scheduler", None)]
    assert runs(out) == [("run.started", "s2", "scheduler")]


def test_a_wait_for_a_job_later_the_same_night_keeps_the_run():
    m = manager()
    out = feed(
        m,
        ev(0, "scheduler.state", state="running"),
        slew(5),
        sched_log(3600, PARK_UNTIL.format(when="Mon Nov 16 23:30:00 2026")),
        sched_log(3601, PARK_UNTIL.format(when="Tue Nov 17 01:30:00 2026")),  # after midnight
    )
    assert runs(out) == [("run.started", "s1", "scheduler")]


def test_the_next_jobs_time_is_read_with_or_without_its_offset():
    def at(text):
        nxt = session.NEXT_JOB.match(text)
        return session.next_job_time(nxt) if nxt else None

    line = "Job 'X' scheduled for execution at Sun Dec 6 18:53:10 2026{tz}. Parking the mount…"
    # With "UTC-05:00", the instant is 23:53:10 UTC whatever the rig's own time zone.
    assert at(line.format(tz=" UTC-05:00")) == pytest.approx(
        datetime.fromisoformat("2026-12-06T23:53:10+00:00").timestamp()
    )
    assert at(line.format(tz="")) == datetime(2026, 12, 6, 18, 53, 10).timestamp()
    assert at("Job 'X' scheduled for execution at Sun Foo 6 18:53:10 2026.") is None
