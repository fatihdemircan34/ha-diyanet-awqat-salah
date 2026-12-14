"""Data coordinator, disk cache and prayer time scheduler."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    AwqatSalahAuthError,
    AwqatSalahClient,
    AwqatSalahError,
    PrayerDay,
    ReligiousDay,
    TokenData,
    parse_prayer_day,
    parse_religious_days,
)
from .const import (
    CONF_CITY_ID,
    CONF_CITY_NAME,
    CONF_NOTIFY_AT_TIME,
    CONF_NOTIFY_ENTITIES,
    CONF_NOTIFY_PRAYERS,
    CONF_NOTIFY_SERVICES,
    CONF_REMINDER_MINUTES,
    DEFAULT_NOTIFY_AT_TIME,
    DEFAULT_NOTIFY_PRAYERS,
    DEFAULT_REMINDER_MINUTES,
    DOMAIN,
    EVENT_PRAYER_TIME,
    EVENT_TYPE_REMINDER,
    EVENT_TYPE_TIME,
    MAX_CACHE_AGE,
    MESSAGES,
    MIN_FETCH_INTERVAL,
    MIN_FUTURE_DAYS,
    STORAGE_VERSION,
    UPDATE_INTERVAL,
    language_key,
    prayer_name,
)

_LOGGER = logging.getLogger(__name__)

type AwqatSalahConfigEntry = ConfigEntry[AwqatSalahCoordinator]

_KIND_MIDNIGHT = "midnight"
TRIGGER_GRACE = timedelta(minutes=5)


class AwqatSalahCoordinator(DataUpdateCoordinator[dict[date, PrayerDay]]):
    """Fetch prayer times sparingly and fire notifications/events on time."""

    config_entry: AwqatSalahConfigEntry

    def __init__(self, hass: HomeAssistant, entry: AwqatSalahConfigEntry) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.data[CONF_CITY_ID]}",
            update_interval=UPDATE_INTERVAL,
        )
        self.city_id: int = int(entry.data[CONF_CITY_ID])
        self.city_name: str = entry.data.get(CONF_CITY_NAME) or str(self.city_id)
        self.religious_days: list[ReligiousDay] = []
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._stored: dict[str, Any] = {}
        self._loaded = False
        self._days: dict[date, PrayerDay] = {}
        self._unsub_timer: CALLBACK_TYPE | None = None
        self._last_fired: datetime | None = None
        self.client = AwqatSalahClient(
            async_get_clientsession(hass),
            entry.data[CONF_EMAIL],
            entry.data[CONF_PASSWORD],
            on_tokens=self._tokens_updated,
        )

    # ------------------------------------------------------------------ cache

    async def _async_load(self) -> None:
        self._stored = await self._store.async_load() or {}
        self._loaded = True
        if tokens := TokenData.from_dict(self._stored.get("tokens") or {}):
            self.client = AwqatSalahClient(
                async_get_clientsession(self.hass),
                self.config_entry.data[CONF_EMAIL],
                self.config_entry.data[CONF_PASSWORD],
                tokens=tokens,
                on_tokens=self._tokens_updated,
            )
        self._days = self._parse_days(self._stored.get("prayer_raw") or [])
        self._rebuild_religious_days()

    @callback
    def _tokens_updated(self, tokens: TokenData) -> None:
        self._stored["tokens"] = tokens.as_dict()
        self._store.async_delay_save(lambda: self._stored, 1)

    def _parse_days(self, raw: list[dict[str, Any]]) -> dict[date, PrayerDay]:
        days: dict[date, PrayerDay] = {}
        for item in raw:
            if day := parse_prayer_day(item, dt_util.get_default_time_zone()):
                days[day.date] = day
        return days

    def _rebuild_religious_days(self) -> None:
        days: list[ReligiousDay] = []
        for raw in (self._stored.get("religious") or {}).values():
            days.extend(parse_religious_days(raw))
        self.religious_days = sorted(days, key=lambda item: item.date)

    def _needs_fetch(self, today: date) -> bool:
        if today not in self._days:
            return True
        fetched = dt_util.parse_datetime(self._stored.get("fetched_at") or "")
        if fetched is None:
            return True
        age = dt_util.utcnow() - fetched
        if age < MIN_FETCH_INTERVAL:
            return False
        future_days = sum(1 for day in self._days if day > today)
        return future_days < MIN_FUTURE_DAYS or age > MAX_CACHE_AGE

    async def _async_update_data(self) -> dict[date, PrayerDay]:
        if not self._loaded:
            await self._async_load()
        today = dt_util.now().date()

        if self._needs_fetch(today):
            try:
                raw = await self.client.async_get_monthly_raw(self.city_id)
            except AwqatSalahAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except AwqatSalahError as err:
                if today not in self._days:
                    raise UpdateFailed(str(err)) from err
                _LOGGER.warning(
                    "Could not refresh prayer times, using cached data: %s", err
                )
            else:
                fresh = self._parse_days(raw)
                if not fresh:
                    if today not in self._days:
                        raise UpdateFailed("API returned no usable prayer times")
                else:
                    # Keep yesterday so events around midnight stay available.
                    keep_from = today - timedelta(days=1)
                    merged = {
                        day: value
                        for day, value in {**self._days, **fresh}.items()
                        if day >= keep_from
                    }
                    self._days = merged
                    self._stored["prayer_raw"] = [
                        merged[day].raw for day in sorted(merged)
                    ]
                    self._stored["fetched_at"] = dt_util.utcnow().isoformat()
                    await self._store.async_save(self._stored)

        if today not in self._days:
            raise UpdateFailed("No prayer times available for today")

        await self._async_update_religious_days(today)
        # A pending timer always points at the earliest trigger; replacing it
        # here could drop a trigger that is due right now.
        if self._unsub_timer is None:
            self._schedule_next()
        return self._days

    async def _async_update_religious_days(self, today: date) -> None:
        """Fetch religious days once per year; failures are not fatal."""
        years = [today.year] + ([today.year + 1] if today.month == 12 else [])
        religious: dict[str, Any] = self._stored.setdefault("religious", {})
        attempts: dict[str, str] = self._stored.setdefault("religious_attempts", {})
        changed = False
        for year in years:
            key = str(year)
            if religious.get(key):
                continue
            last = dt_util.parse_datetime(attempts.get(key) or "")
            if last and dt_util.utcnow() - last < MIN_FETCH_INTERVAL:
                continue
            attempts[key] = dt_util.utcnow().isoformat()
            changed = True
            try:
                raw = await self.client.async_get_religious_days_raw(year)
            except AwqatSalahError as err:
                _LOGGER.debug("Could not fetch religious days for %s: %s", year, err)
                continue
            if raw and not parse_religious_days(raw):
                _LOGGER.warning(
                    "Religious days for %s have an unknown format; keys: %s",
                    year,
                    sorted(raw[0]),
                )
            religious[key] = raw
        for key in [key for key in religious if int(key) < today.year]:
            religious.pop(key)
            attempts.pop(key, None)
            changed = True
        if changed:
            await self._store.async_save(self._stored)
            self._rebuild_religious_days()

    async def async_remove_store(self) -> None:
        """Delete the cache (called when the entry is removed)."""
        await self._store.async_remove()

    # ---------------------------------------------------------------- helpers

    @property
    def today(self) -> PrayerDay | None:
        """Return today's prayer times."""
        return self._days.get(dt_util.now().date())

    def next_prayer(self, now: datetime | None = None) -> tuple[str, datetime] | None:
        """Return the next prayer and its time."""
        now = now or dt_util.utcnow()
        upcoming = [
            (moment, prayer)
            for day in self._days.values()
            for prayer, moment in day.times.items()
            if moment > now
        ]
        if not upcoming:
            return None
        moment, prayer = min(upcoming)
        return prayer, moment

    @property
    def _options(self) -> dict[str, Any]:
        return dict(self.config_entry.options)

    # -------------------------------------------------------------- scheduler

    def _upcoming_triggers(self, now: datetime) -> list[tuple[datetime, str, str]]:
        reminder = int(self._options.get(CONF_REMINDER_MINUTES, DEFAULT_REMINDER_MINUTES))
        triggers: list[tuple[datetime, str, str]] = []
        for day in self._days.values():
            for prayer, moment in day.times.items():
                triggers.append((moment, EVENT_TYPE_TIME, prayer))
                if reminder > 0:
                    triggers.append(
                        (moment - timedelta(minutes=reminder), EVENT_TYPE_REMINDER, prayer)
                    )
        # Entities showing "today" must roll over at local midnight.
        midnight = dt_util.start_of_local_day(dt_util.now() + timedelta(days=1))
        triggers.append((midnight, _KIND_MIDNIGHT, ""))
        # Triggers that became due while the previous ones were handled are
        # still delivered, unless they are stale (e.g. after a suspend).
        threshold = now
        if self._last_fired is not None:
            threshold = max(self._last_fired, now - TRIGGER_GRACE)
        return sorted(item for item in triggers if item[0] > threshold)

    @callback
    def _schedule_next(self) -> None:
        self._cancel_timer()
        triggers = self._upcoming_triggers(dt_util.utcnow())
        if not triggers:
            return
        when = triggers[0][0]
        due = [item for item in triggers if item[0] == when]

        async def _fire(_now: datetime) -> None:
            self._unsub_timer = None
            self._last_fired = when
            for moment, kind, prayer in due:
                if kind == _KIND_MIDNIGHT:
                    continue
                await self._async_handle_trigger(moment, kind, prayer)
            if any(kind == _KIND_MIDNIGHT for _, kind, _ in due):
                # Also checks whether the cache needs to be refreshed.
                await self.async_request_refresh()
            self.async_update_listeners()
            self._schedule_next()

        self._unsub_timer = async_track_point_in_time(self.hass, _fire, when)

    @callback
    def _cancel_timer(self) -> None:
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None

    async def async_shutdown(self) -> None:
        """Cancel the scheduler."""
        self._cancel_timer()
        await super().async_shutdown()

    async def _async_handle_trigger(
        self, moment: datetime, kind: str, prayer: str
    ) -> None:
        options = self._options
        reminder = int(options.get(CONF_REMINDER_MINUTES, DEFAULT_REMINDER_MINUTES))
        language = self.hass.config.language
        prayer_time = (
            moment + timedelta(minutes=reminder)
            if kind == EVENT_TYPE_REMINDER
            else moment
        )
        self.hass.bus.async_fire(
            EVENT_PRAYER_TIME,
            {
                "type": kind,
                "prayer": prayer,
                "prayer_name": prayer_name(prayer, language),
                "time": prayer_time.isoformat(),
                "city": self.city_name,
                "city_id": self.city_id,
                "entry_id": self.config_entry.entry_id,
            },
        )
        if prayer not in options.get(CONF_NOTIFY_PRAYERS, DEFAULT_NOTIFY_PRAYERS):
            return
        if kind == EVENT_TYPE_TIME and not options.get(
            CONF_NOTIFY_AT_TIME, DEFAULT_NOTIFY_AT_TIME
        ):
            return
        await self._async_notify(kind, prayer, prayer_time, reminder)

    def _format_message(
        self, kind: str, prayer: str, prayer_time: datetime, minutes: int = 0
    ) -> tuple[str, str]:
        language = self.hass.config.language
        texts = MESSAGES[language_key(language)]
        local = prayer_time.astimezone(prayer_time.tzinfo or dt_util.get_default_time_zone())
        message = texts[kind].format(
            prayer=prayer_name(prayer, language),
            city=self.city_name,
            time=local.strftime("%H:%M"),
            minutes=minutes,
        )
        return texts["title"], message

    async def _async_notify(
        self, kind: str, prayer: str, prayer_time: datetime, minutes: int = 0
    ) -> int:
        """Send a message to all configured notification targets."""
        options = self._options
        title, message = self._format_message(kind, prayer, prayer_time, minutes)
        sent = 0
        for target in options.get(CONF_NOTIFY_SERVICES, []):
            service = target.split(".", 1)[-1]
            try:
                await self.hass.services.async_call(
                    "notify", service, {"title": title, "message": message}
                )
                sent += 1
            except HomeAssistantError as err:
                _LOGGER.warning("Could not notify via notify.%s: %s", service, err)
        if entities := options.get(CONF_NOTIFY_ENTITIES, []):
            try:
                await self.hass.services.async_call(
                    "notify",
                    "send_message",
                    {"entity_id": entities, "title": title, "message": message},
                )
                sent += len(entities)
            except HomeAssistantError as err:
                _LOGGER.warning("Could not notify %s: %s", entities, err)
        return sent

    async def async_send_test_notification(self) -> None:
        """Send a test message to the configured notification targets."""
        upcoming = self.next_prayer()
        if upcoming is None:
            raise HomeAssistantError("No prayer time data available")
        prayer, moment = upcoming
        if not await self._async_notify("test", prayer, moment):
            raise HomeAssistantError(
                "No notification target is configured (or all of them failed); "
                "choose one in the integration options"
            )
