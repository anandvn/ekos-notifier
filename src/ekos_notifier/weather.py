"""The "Weather alert" (High) and its all-clear "Weather OK" (docs/design.md, "Alerts").

From INDI's standard weather interface (``weather.status`` events, see ``indi.decode``): every
weather driver has lights for its critical readings (rain, wind, clouds, forecast…), each Ok,
Busy (near its limit) or Alert (past it), against limits set in the driver. That works for a
cloud and rain sensor at the rig (an AAG CloudWatcher) and for OpenWeatherMap's regional
weather alike, which is why it's built on the interface rather than on one driver (issue #54).
Ekos's Scheduler can park the mount when a weather device goes to Alert; this says why.

- **Weather alert:** a reading goes to Alert. Sent at any time, session or not, like the battery
  alerts: rain while setting up or waiting for dark matters too. It names each reading past
  its limit with its value, and says when the source is regional (``sources``).
- **Weather OK:** once nothing has been in Alert for ``clear_after`` seconds (10 min), so a
  reading flickering at its limit doesn't send a stream of alerts.
- **Per reading, a weather station at the rig wins** over a secondary source (OpenWeatherMap):
  a secondary source's light counts only for a reading no direct device watches. Seen in a
  real dump (#54): a Pegasus PPBM's weather status watches only temperature, so OpenWeatherMap's
  rain still counts beside it, while its temperature doesn't. Readings match by their INDI
  name (``WEATHER_RAIN_HOUR``); drivers that name the same reading differently both count.
- **The forecast reading** (``WEATHER_FORECAST``) is a level, 0, 1 or 2, not a measurement, and
  is named as one: "forecast: alert (2)", not "Weather 2". OpenWeatherMap's driver puts its
  light in Alert at 1 as well as at 2. Seen live (2026-12-02): its regional forecast went to 1
  and back four times in a clear night, each a High alert. So a *secondary* source's forecast
  at 1 counts as a warning, not an Alert: it sends no Weather alert but a Normal **Regional
  forecast** notice (in the digest), once until the forecast has been back at 0 for
  ``clear_after``. At 2 it's a Weather alert as before. Ekos itself still sees the light in
  Alert, which the notice says.
- Pre-flight: the status at the session's start, as a warning when a reading is in Alert or
  near its limit.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ekos_notifier import sources
from ekos_notifier.alerts import SessionRule, make_alert, minutes
from ekos_notifier.events import Event
from ekos_notifier.i18n import N_, _

CLEAR_AFTER = 600.0
# Seconds to wait after a reading goes to Alert before sending: drivers update their lights
# before their readings, so this lets the same cycle's values arrive (seen on the simulator).
SETTLE = 5.0
RANK = {"idle": 0, "ok": 1, "warning": 2, "alert": 3}
FORECAST = "WEATHER_FORECAST"
FORECAST_LEVELS = {0: N_("clear"), 1: N_("warning"), 2: N_("alert")}


class WeatherRule(SessionRule):
    SETTINGS = ("clear_after",)

    def __init__(self, clear_after: float = CLEAR_AFTER) -> None:
        super().__init__()
        self.clear_after = clear_after
        self._status: dict[str, dict[str, Any]] = {}  # device -> latest weather.status data
        self._secondary: set[str] = set()
        self._raised = False
        self._calm_since: float | None = None  # nothing in Alert since, while raised
        self._alert_since: float | None = None  # in Alert since, not yet sent
        self._forecast_sent = False  # the Regional forecast notice, until it's clear again
        self._forecast_clear_since: float | None = None

    # Weather doesn't wait for a session, like the battery.
    def tick(self, now: float) -> list[Event]:
        return self.on_tick(now)

    def resume(self, session_id: str | None, alerts: Iterable[Event] = ()) -> None:
        super().resume(session_id, alerts)
        for a in alerts:
            if a.data.get("rule") == "weather_alert":
                self._raised = True
            elif a.data.get("rule") == "weather_forecast":
                self._forecast_sent = True
            elif a.data.get("rule") == "weather_ok":
                self._raised = False

    def on_session_closed(self) -> None:
        pass  # the weather goes on

    # -- events ------------------------------------------------------------------------------

    def on_event(self, event: Event) -> list[Event]:
        kind, d = event.kind, event.data
        if kind == "weather.status" and d.get("device"):
            sources.note(self._secondary, d)
            self._status[d["device"]] = d
            return self._check(event.ts)
        if kind == "indi.capabilities":
            keep = set(d.get("metrics", {}).get("weather.status", []))
            self._status = {k: v for k, v in self._status.items() if k in keep}
            return self._check(event.ts)
        return []

    def on_tick(self, now: float) -> list[Event]:
        since = self._alert_since
        if since is not None and now - since >= SETTLE:
            self._alert_since = None
            self._raised = True
            return [self._alert(now, self._counted())]
        calm = self._calm_since
        if not self._raised or calm is None or now - calm < self.clear_after:
            return []
        self._raised = False
        self._calm_since = None
        body = _("The weather has been within its limits for {duration}.").format(
            duration=minutes(self.clear_after)
        )
        return [
            make_alert(
                now, self.session, "weather_ok", "normal", _("Weather OK"), body, immediate=True
            )
        ]

    def preflight(self, now: float) -> list[tuple[bool, str]]:
        counted = self._counted()
        state = self._state(counted)
        if state == "idle":
            return []
        if state in ("alert", "warning"):
            text = "; ".join(
                _("{device}: {readings}").format(
                    device=device, readings=self._readings(device, names)
                )
                for device, names in self._by_state(counted, state).items()
            )
            if state == "alert":
                return [(False, _("weather alert from {readings}").format(readings=text))]
            return [(False, _("weather near its limits ({readings})").format(readings=text))]
        devices = ", ".join(sorted(d for d, lights in counted.items() if lights))
        return [(True, _("weather OK ({device})").format(device=devices))]

    # -- helpers -------------------------------------------------------------------------------

    def _counted(self) -> dict[str, dict[str, str]]:
        """device -> {reading: state} for the lights that count: every direct device's, and a
        secondary source's for the readings no direct device watches."""
        direct = {
            name
            for device, status in self._status.items()
            if device not in self._secondary
            for name in status.get("lights") or {}
        }
        out = {}
        for device, status in self._status.items():
            lights = {
                n: (v or {}).get("state", "idle") for n, v in (status.get("lights") or {}).items()
            }
            if device in self._secondary:
                lights = {n: s for n, s in lights.items() if n not in direct}
                if lights.get(FORECAST) == "alert" and self._forecast_level(device) == 1:
                    lights[FORECAST] = "warning"  # a regional forecast at 1: not an Alert
            out[device] = lights
        return out

    @staticmethod
    def _state(counted: dict[str, dict[str, str]]) -> str:
        states = [s for lights in counted.values() for s in lights.values()]
        return max(states, key=RANK.get, default="idle")

    @staticmethod
    def _by_state(counted: dict[str, dict[str, str]], state: str) -> dict[str, list[str]]:
        out = {}
        for device in sorted(counted):
            names = sorted(n for n, s in counted[device].items() if s == state)
            if names:
                out[device] = names
        return out

    def _forecast_level(self, device: str) -> int | None:
        status = self._status.get(device, {})
        label = ((status.get("lights") or {}).get(FORECAST) or {}).get("label") or FORECAST
        value = (status.get("values") or {}).get(label)
        return int(value) if isinstance(value, (int, float)) and value == int(value) else None

    def _readings(self, device: str, names: Iterable[str]) -> str:
        """ "Rain precip (mm) 1.2, Wind (m/s) 14": the driver's labels, with their values."""
        status = self._status.get(device, {})
        lights = status.get("lights") or {}
        values = status.get("values") or {}
        parts = []
        for name in names:
            level = self._forecast_level(device) if name == FORECAST else None
            if level in FORECAST_LEVELS:
                parts.append(
                    _("forecast: {level} ({value})").format(
                        level=_(FORECAST_LEVELS[level]), value=level
                    )
                )
                continue
            label = (lights.get(name) or {}).get("label") or name
            value = values.get(label)
            parts.append(f"{label} {value:g}" if isinstance(value, (int, float)) else label)
        return ", ".join(parts)

    def _forecast_notice(self, ts: float, counted: dict[str, dict[str, str]]) -> list[Event]:
        """The Normal "Regional forecast" notice for a secondary source's forecast at 1."""
        warned = [
            d
            for d, lights in counted.items()
            if d in self._secondary
            and lights.get(FORECAST) == "warning"
            and self._forecast_level(d) == 1
        ]
        raised = any(
            d in self._secondary and lights.get(FORECAST) in ("warning", "alert")
            for d, lights in counted.items()
        )
        if not warned and raised:
            self._forecast_clear_since = None  # at 2: a Weather alert, and not clear either
            return []
        if not warned:
            if self._forecast_sent:
                if self._forecast_clear_since is None:
                    self._forecast_clear_since = ts
                elif ts - self._forecast_clear_since >= self.clear_after:
                    self._forecast_sent, self._forecast_clear_since = False, None
            return []
        self._forecast_clear_since = None
        if self._forecast_sent:
            return []
        self._forecast_sent = True
        device = warned[0]
        body = "\n".join(
            [
                _("{device}'s forecast for the area: warning (1; 2 is an alert).").format(
                    device=device
                ),
                _("That's regional weather from the internet, not measured at the rig."),
                _(
                    "Ekos reads it as a weather alert: a Scheduler set to park on bad weather"
                    " will park."
                ),
            ]
        )
        return [
            make_alert(
                ts,
                self.session,
                "weather_forecast",
                "normal",
                _("Regional forecast: warning"),
                body,
            )
        ]

    def _check(self, ts: float) -> list[Event]:
        counted = self._counted()
        notice = self._forecast_notice(ts, counted)
        if self._state(counted) == "alert":
            self._calm_since = None
            if not self._raised and self._alert_since is None:
                self._alert_since = ts  # sent once SETTLE has passed (on_tick)
        else:
            self._alert_since = None  # a blip shorter than SETTLE sends nothing
            if self._raised and self._calm_since is None:
                self._calm_since = ts
        return notice

    def _alert(self, now: float, counted: dict[str, dict[str, str]]) -> Event:
        alerting = self._by_state(counted, "alert")
        lines = [
            _("{device} reports, past its limits: {readings}.").format(
                device=device, readings=self._readings(device, names)
            )
            for device, names in alerting.items()
        ]
        if alerting and all(d in self._secondary for d in alerting):
            lines.append(_("That's regional weather from the internet, not measured at the rig."))
        lines.append(
            _(
                "If Ekos is set to park on bad weather, it will now. Check the sky, and cover the"
                " rig if rain is coming."
            )
        )
        return make_alert(
            now, self.session, "weather_alert", "high", _("Weather alert"), "\n".join(lines)
        )
