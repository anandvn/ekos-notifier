from ekos_notifier.events import Event
from ekos_notifier.mount import MountRule


def ev(ts, kind, sid="s1", **data):
    return Event(ts, kind, data, "ekos", sid)


START = ev(0, "run.started", night="2026-12-09")


def state(ts, s):
    return ev(ts, "mount.state", state=s, code=0)


def timeline(rule, events, until, step=10.0):
    out, now = [], None
    for e in sorted(events, key=lambda e: e.ts):
        if now is not None:
            while now + step < e.ts:
                now += step
                out += rule.tick(now)
        out += rule.handle(e)
        now = e.ts
    while now + step <= until:
        now += step
        out += rule.tick(now)
    return out


# Seen live (#66), from 23:39:17: error, then idle/tracking for a second or three between errors
# until the status stayed error for the rest of the night.
FLAP = [state(100, "tracking"), ev(101, "mount.coords", ra=5.4, dec=33.4, device="ZWO AM5 WiFi")]
FLAP += [state(1000, "error")]
FLAP += [
    ev(
        1000,
        "ekos.log",
        module="Guide",
        text="Mount reports an error while guiding is active. "
        "Guide corrections may not reach the mount.",
    )
]
for i in range(20):
    t = 1160 + 6 * i
    FLAP += [
        state(t, "idle"),
        state(t + 2, "error"),
        state(t + 3, "tracking"),
        state(t + 5, "error"),
    ]


def test_a_mount_in_error_for_two_minutes_through_flapping():
    out = timeline(MountRule(), [START, *FLAP], until=3000)
    [alert] = out
    assert alert.data["rule"] == "mount_not_responding" and alert.data["priority"] == "high"
    assert 1120 <= alert.ts <= 1130
    body = alert.data["body"]
    assert "ZWO AM5 WiFi in error since" in body and "(2 min)" in body
    assert "Mount reports an error while guiding is active" in body


def test_responding_again_once_a_good_status_holds():
    events = [START, *FLAP, state(1400, "tracking")]
    out = timeline(MountRule(), events, until=1600)
    assert [a.data["rule"] for a in out] == ["mount_not_responding", "mount_responding"]
    assert out[1].ts >= 1460 and out[1].data["immediate"]
    assert "tracking again" in out[1].data["body"]


def test_a_short_error_is_silent():
    events = [START, state(100, "tracking"), state(500, "error"), state(560, "tracking")]
    assert timeline(MountRule(), events, until=2000) == []


def test_not_outside_a_run_nor_when_ekos_stops():
    outside = [ev(e.ts, e.kind, sid=None, **e.data) for e in FLAP]
    assert timeline(MountRule(), outside, until=3000) == []
    stopped = [START, state(100, "error"), ev(150, "ekos.state", state="idle")]
    assert timeline(MountRule(), stopped, until=1000) == []


def test_resume_does_not_repeat_the_alert():
    rule = MountRule()
    rule.resume("s1", [ev(0, "alert", rule="mount_not_responding")])
    assert timeline(rule, [state(10, "error")], until=1000) == []
