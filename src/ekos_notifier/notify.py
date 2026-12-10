"""Send alerts from the store through Apprise (docs/design.md, "Alerts" and "Offline behavior").

The notifier is a consumer of the store: it reads ``alert`` events it hasn't seen, adds an
``outbox`` row per alert and notifier URL, and sends pending rows. A failed send is retried with
backoff, but only while the alert is still worth acting on: one not delivered within ``max_age``
seconds of being raised is marked ``dropped``, never sent late (a night's worth of stale alerts
arriving when you get home helps nobody). The alert itself stays in the store for the GUI and
the session export. Nothing the notifier does can block recording.

Which alerts are sent now: Emergency and High always; Normal and Quiet when marked ``immediate``
(the rest wait for the hourly digest); never one the user turned ``off`` (``messages:`` in the
config, applied as alerts are raised; see ``ekos_notifier.messages``).

A misfiring rule can't flood you (#64: one raised Clouds three times a second all night and used
up a month of Pushover in five hours). Per notifier:

- **One of a kind per ``COOLDOWN``:** an alert from a rule that was sent less than 10 minutes ago
  is held instead.
- **At most ``MAX_PER_HOUR`` sent in any hour**, Emergencies apart; the rest are held.
- **Too many requests:** a notifier answering ``429`` (Pushover's monthly limit, ntfy's rate
  limit) is paused for ``PAUSE`` seconds rather than tried again for every alert.

The hourly digest is exempt from the first two, and lists what was held: every alert is in it.

Priorities map onto notifiers that have levels: Pushover (Emergency repeats every 60 s until
acknowledged, for up to an hour) and ntfy. Other notifiers get the priority in the title.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ekos_notifier.i18n import _
from ekos_notifier.store import Store

log = logging.getLogger(__name__)

CONSUMER = "notify"
MAX_AGE = 600.0  # seconds: undelivered alerts older than this are dropped
RETRY_DELAYS = (15, 30, 60, 120)  # then every 2 minutes, until MAX_AGE
MAX_BACKOFF = 60.0  # seconds between passes after repeated failures
COOLDOWN = 600.0  # seconds: one alert from a rule per this long
MAX_PER_HOUR = 20  # alerts sent per notifier per hour, Emergencies apart
PAUSE = 3600.0  # seconds a notifier answering "429 Too Many Requests" is left alone
UNLIMITED = {"digest"}  # rules the cooldown and the hourly cap don't apply to
TOO_MANY = re.compile(r"\b429\b|too many requests", re.IGNORECASE)

PUSHOVER = {
    "emergency": {"priority": "emergency", "interval": "60", "expire": "3600"},
    "high": {"priority": "high"},
    "normal": {"priority": "normal"},
    "quiet": {"priority": "low"},
}
NTFY = {"emergency": "max", "high": "high", "normal": "default", "quiet": "low"}
TITLE_PREFIX = {"emergency": "EMERGENCY: ", "high": "Important: "}

Sender = Callable[[str, str, str, str], "str | None"]  # (url, priority, title, body) -> error


def sink_id(url: str) -> str:
    """A stable, non-secret name for a notifier URL (URLs hold keys; they're never stored)."""
    return hashlib.sha256(url.encode()).hexdigest()[:12]


def with_priority(url: str, priority: str) -> tuple[str, bool]:
    """The URL with priority parameters for notifiers that have levels, and whether it does."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    if scheme in ("pover", "pushover"):
        params.update(PUSHOVER.get(priority, {}))
    elif scheme in ("ntfy", "ntfys"):
        params["priority"] = NTFY.get(priority, "default")
    else:
        return url, False
    return urlunsplit(parts._replace(query=urlencode(params))), True


def send_apprise(url: str, priority: str, title: str, body: str) -> str | None:
    """Send one message; ``None`` on success, else the reason it failed."""
    import apprise  # imported here: only the notifier needs it

    target, has_levels = with_priority(url, priority)
    if not has_levels:
        title = TITLE_PREFIX.get(priority, "") + title
    ap = apprise.Apprise()
    if not ap.add(target):
        return _("not a valid Apprise URL")
    with apprise.LogCapture(level=logging.WARNING) as captured:
        ok = ap.notify(title=title, body=body)
        details = captured.getvalue().strip()
    if ok:
        return None
    return (details.splitlines()[-1] if details else _("send failed"))[:500]


def init_cursor(store: Store) -> None:
    """On a database the notifier hasn't used, start from now rather than sending old alerts.
    Called before the service writes anything, so no new alert can slip in first."""
    with store.db:
        store.db.execute(
            "INSERT OR IGNORE INTO consumers SELECT ?, COALESCE(MAX(id), 0) FROM events",
            (CONSUMER,),
        )


def should_send(data: dict) -> bool:
    if data.get("off"):
        return False  # the user turned it off (messages:)
    priority = data.get("priority")
    # Immediate alerts go at their own priority: a Quiet "All's well" digest arrives silently.
    return priority in ("emergency", "high") or bool(data.get("immediate"))


def _counts(rule: str, priority: str | None) -> bool:
    """Whether a sent alert counts toward the hourly cap: Emergencies and the digest don't."""
    return rule not in UNLIMITED and priority != "emergency"


class Notifier:
    def __init__(
        self,
        store_path: str | Path,
        urls: list[str],
        *,
        send: Sender = send_apprise,
        poll: float = 2.0,
        clock: Callable[[], float] = time.time,
        retry_delays: tuple[float, ...] = RETRY_DELAYS,
        max_age: float = MAX_AGE,
        cooldown: float = COOLDOWN,
        max_per_hour: int = MAX_PER_HOUR,
        pause: float = PAUSE,
    ) -> None:
        self.store_path = store_path
        self.urls = {sink_id(u): u for u in urls}
        self.send = send
        self.poll = poll
        self.clock = clock
        self.retry_delays = retry_delays
        self.max_age = max_age
        self.cooldown = cooldown
        self.max_per_hour = max_per_hour
        self.pause = pause
        self.sent = 0
        # Per notifier: (sent_at, rule, counts toward the cap) of the last hour's sends, and
        # when it may be tried again after a 429. Filled from the outbox on the first pass, so
        # a restart doesn't reset them.
        self._recent: dict[str, deque[tuple[float, str, bool]]] | None = None
        self._paused: dict[str, float] = {}
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="notify")
        self._store: Store | None = None

    async def run(self) -> None:
        """Pass after pass until cancelled. A pass that fails (the database busy on a slow SD
        card, a notifier library raising) is logged and retried with a growing delay: the
        notifier never takes the service down with it, and what's unsent stays queued."""
        loop = asyncio.get_running_loop()
        failures = 0
        try:
            while True:
                try:
                    await loop.run_in_executor(self._executor, self.step)
                    failures = 0
                except Exception:  # noqa: BLE001 - keep sending; the outbox remembers
                    failures += 1
                    log.exception("notifier: a pass failed (%d in a row); retrying", failures)
                    await asyncio.sleep(min(self.poll * 2**failures, MAX_BACKOFF))
                    continue
                await asyncio.sleep(self.poll)
        finally:
            if self._store is not None:
                await loop.run_in_executor(self._executor, self._store.close)
                self._store = None
            self._executor.shutdown(wait=False)

    def step(self) -> None:
        """Queue new alerts, then try everything due. Runs on the notifier's own thread."""
        if self._store is None:
            self._store = Store(self.store_path)
        self._queue_new(self._store)
        self._send_due(self._store)

    def _queue_new(self, store: Store) -> None:
        db = store.db
        init_cursor(store)
        last = db.execute(
            "SELECT last_event_id FROM consumers WHERE name = ?", (CONSUMER,)
        ).fetchone()[0]
        while True:
            batch = store.events_after_with_ids(last, kinds=["alert"], limit=200)
            if not batch:
                break
            with db:
                for event_id, event in batch:
                    status = "pending" if should_send(event.data) else "held"
                    for sink in self.urls:
                        db.execute(
                            "INSERT OR IGNORE INTO outbox (event_id, sink, status, next_try)"
                            " VALUES (?, ?, ?, ?)",
                            (event_id, sink, status, self.clock()),
                        )
                last = batch[-1][0]
                db.execute(
                    "UPDATE consumers SET last_event_id = ? WHERE name = ?", (last, CONSUMER)
                )

    def _load_recent(self, store: Store) -> dict[str, deque[tuple[float, str, bool]]]:
        recent: dict[str, deque[tuple[float, str, bool]]] = {sink: deque() for sink in self.urls}
        rows = store.db.execute(
            "SELECT o.sink, o.sent_at, json_extract(e.data, '$.rule') AS rule, e.priority"
            " FROM outbox o JOIN events e ON e.id = o.event_id"
            " WHERE o.status = 'sent' AND o.sent_at > ? ORDER BY o.sent_at",
            (self.clock() - 3600.0,),
        ).fetchall()
        for row in rows:
            if row["sink"] in recent:
                rule = row["rule"] or ""
                recent[row["sink"]].append((row["sent_at"], rule, _counts(rule, row["priority"])))
        return recent

    def _limited(self, sink: str, rule: str, priority: str, now: float) -> str | None:
        """Why this alert is held rather than sent to ``sink`` now, or None to send it."""
        assert self._recent is not None
        recent = self._recent.setdefault(sink, deque())
        while recent and now - recent[0][0] > 3600.0:
            recent.popleft()
        if rule in UNLIMITED:
            return None
        last = max((t for t, r, _ in recent if r == rule), default=None)
        if last is not None and now - last < self.cooldown:
            return f"one {rule} alert per {self.cooldown / 60:g} min: held for the digest"
        counted = sum(1 for *_, counts in recent if counts)
        if _counts(rule, priority) and counted >= self.max_per_hour:
            return f"over {self.max_per_hour} alerts in an hour: held for the digest"
        return None

    def _send_due(self, store: Store) -> None:
        db = store.db
        if self._recent is None:
            self._recent = self._load_recent(store)
        rows = db.execute(
            "SELECT o.id, o.sink, o.attempts, o.last_error, e.ts, e.data"
            " FROM outbox o JOIN events e"
            " ON e.id = o.event_id WHERE o.status = 'pending' AND o.next_try <= ?"
            " ORDER BY CASE e.priority WHEN 'emergency' THEN 0 WHEN 'high' THEN 1 ELSE 2 END,"
            " o.id",
            (self.clock(),),
        ).fetchall()
        for row in rows:
            age = self.clock() - row["ts"]
            if age > self.max_age:
                # Too late to act on: drop it rather than deliver it late.
                # Keep why it failed: the journal that logged it may not survive a reboot (seen
                # live: a StellarMate rig's didn't, and the outbox said only "not delivered").
                why = f"not delivered within {self.max_age / 60:g} min"
                if row["last_error"]:
                    why += f"; last error: {row['last_error']}"
                with db:
                    db.execute(
                        "UPDATE outbox SET status = 'dropped', last_error = ? WHERE id = ?",
                        (why, row["id"]),
                    )
                log.info("dropped undelivered alert (%d min old): %s", age // 60, why)
                continue
            url = self.urls.get(row["sink"])
            if url is None:  # notifier removed from the config since this was queued
                with db:
                    db.execute(
                        "UPDATE outbox SET status = 'failed', last_error = ? WHERE id = ?",
                        ("notifier no longer configured", row["id"]),
                    )
                continue
            now = self.clock()
            if self._paused.get(row["sink"], 0.0) > now:
                continue  # it said "too many requests": left alone until the pause is over
            data = json.loads(row["data"])
            rule = data.get("rule") or data["title"]
            held = self._limited(row["sink"], rule, data["priority"], now)
            if held is not None:
                with db:
                    db.execute(
                        "UPDATE outbox SET status = 'held', last_error = ? WHERE id = ?",
                        (held, row["id"]),
                    )
                log.warning("held %s alert %r: %s", data["priority"], data["title"], held)
                continue
            error = self.send(url, data["priority"], data["title"], data["body"])
            now = self.clock()
            with db:
                if error is None:
                    self.sent += 1
                    self._recent.setdefault(row["sink"], deque()).append(
                        (now, rule, _counts(rule, data["priority"]))
                    )
                    db.execute(
                        "UPDATE outbox SET status = 'sent', sent_at = ?,"
                        " attempts = attempts + 1, last_error = NULL WHERE id = ?",
                        (now, row["id"]),
                    )
                    log.info("sent %s alert: %s", data["priority"], data["title"])
                else:
                    delay = self.retry_delays[min(row["attempts"], len(self.retry_delays) - 1)]
                    if TOO_MANY.search(error):
                        # Over the service's limit: retrying every alert only adds to it (#64).
                        # What's queued for it waits, and is dropped as it gets too old.
                        self._paused[row["sink"]] = now + self.pause
                        log.warning(
                            "the notifier refused %r as too many requests (%s); not trying it"
                            " again for %g min",
                            data["title"],
                            error,
                            self.pause / 60,
                        )
                    db.execute(
                        "UPDATE outbox SET attempts = attempts + 1, next_try = ?,"
                        " last_error = ? WHERE id = ?",
                        (now + delay, error, row["id"]),
                    )
                    if row["sink"] in self._paused and self._paused[row["sink"]] > now:
                        continue
                    log.warning(
                        "couldn't send %r (%s); retrying in %ds unless it's older than %g min",
                        data["title"],
                        error,
                        delay,
                        self.max_age / 60,
                    )
