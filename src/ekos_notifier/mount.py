"""The "Mount not responding" alert (High, docs/design.md "Alerts").

Seen live (#66): a mount's WiFi link to its INDI driver dropped mid-run and never came back. Ekos
showed the mount in error; guide corrections stopped reaching it, Ekos wouldn't start the
meridian flip ("mount not tracking"), the mount tracked on by itself into its limit, and the
Scheduler couldn't park it at dawn. Every alert that followed (Capture stalled, Guiding poor,
Guiding lost) was a symptom of this one.

- **Mount not responding** (High): while imaging, Ekos has reported the mount's status as
  ``error`` for ``SUSTAIN`` seconds with no steady good status in between. A link that is
  failing flaps (error, idle, tracking, error… every few seconds on the night), so a good
  status only counts once it has held for ``STEADY`` seconds. Quotes what Ekos said about it
  ("Mount reports an error while guiding is active…") when it said something.
- **Mount responding again** (Normal, immediate): a good status has held for ``STEADY`` seconds.

Ekos stopping isn't this alert's business (Ekos stopped with the mount unparked is).
"""

from __future__ import annotations

from collections.abc import Iterable

from ekos_notifier.alerts import SessionRule, hhmm, make_alert, minutes
from ekos_notifier.events import Event
from ekos_notifier.i18n import _, word

SUSTAIN = 120.0
STEADY = 60.0


class MountRule(SessionRule):
    def __init__(self, sustain: float = SUSTAIN, steady: float = STEADY) -> None:
        super().__init__()
        self.sustain = sustain
        self.steady = steady
        self._error_since: float | None = None
        self._good_since: float | None = None  # a good status since the last error
        self._good_state: str | None = None
        self._device: str | None = None
        self._said: str | None = None  # Ekos's own words about the mount's error
        self._raised = False

    def resume(self, session_id: str | None, alerts: Iterable[Event] = ()) -> None:
        super().resume(session_id, alerts)
        for a in alerts:
            if a.data.get("rule") == "mount_not_responding":
                self._raised = True
            elif a.data.get("rule") == "mount_responding":
                self._raised = False

    def on_session_closed(self) -> None:
        self._raised = False

    def on_event(self, event: Event) -> list[Event]:
        kind, d, ts = event.kind, event.data, event.ts
        if kind == "mount.state":
            if d.get("state") == "error":
                if self._error_since is None:
                    self._error_since = ts
                self._good_since = None
            elif self._good_since is None:
                self._good_since, self._good_state = ts, str(d.get("state"))
        elif kind == "mount.coords" and d.get("device"):
            self._device = str(d["device"])
        elif kind == "ekos.log" and self._error_since is not None:
            text = str(d.get("text", ""))
            if text.startswith("Mount ") and "error" in text:
                self._said = text
        elif kind == "kstars.vanished" or (
            kind in ("ekos.state", "indi.state") and d.get("state") in ("idle", "error")
        ):
            self._error_since = self._good_since = None
            self._said = None
        return []

    def on_tick(self, now: float) -> list[Event]:
        if self._error_since is None:
            return []
        if self._good_since is not None and now - self._good_since >= self.steady:
            self._error_since = None
            self._said = None
            if self._raised:
                self._raised = False
                return [self._responding(now)]
            return []
        if not self._raised and now - self._error_since >= self.sustain:
            self._raised = True
            return [self._alert(now)]
        return []

    def _alert(self, now: float) -> Event:
        assert self._error_since is not None
        mount = self._device or _("the mount")
        lines = [
            _("Ekos has reported {mount} in error since {time} ({duration}).").format(
                mount=mount, time=hhmm(self._error_since), duration=minutes(now - self._error_since)
            )
        ]
        if self._said:
            lines.append(_("Ekos: “{text}”").format(text=self._said))
        lines.append(
            _(
                "Guide corrections, the meridian flip and parking can't reach it. Check its"
                " connection (USB or WiFi) and power."
            )
        )
        return make_alert(
            now,
            self.session,
            "mount_not_responding",
            "high",
            _("Mount not responding"),
            "\n".join(lines),
        )

    def _responding(self, now: float) -> Event:
        return make_alert(
            now,
            self.session,
            "mount_responding",
            "normal",
            _("Mount responding again"),
            _("Ekos reports the mount {state} again ({time}).").format(
                state=word(self._good_state or "tracking"), time=hhmm(now)
            ),
            immediate=True,
        )
