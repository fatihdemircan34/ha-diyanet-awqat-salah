"""Calendar with prayer times and religious days.

Automations can use the built-in calendar trigger on this entity.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CALENDAR_EVENT_DURATION, prayer_name
from .coordinator import AwqatSalahConfigEntry
from .entity import AwqatSalahEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AwqatSalahConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the calendar."""
    async_add_entities([AwqatSalahCalendar(entry.runtime_data, "calendar")])


class AwqatSalahCalendar(AwqatSalahEntity, CalendarEntity):
    """Prayer times as calendar events."""

    def _prayer_events(self) -> list[CalendarEvent]:
        language = self.hass.config.language
        city = self.coordinator.city_name
        events = [
            CalendarEvent(
                start=moment,
                end=moment + CALENDAR_EVENT_DURATION,
                summary=prayer_name(prayer, language),
                location=city,
                uid=f"{self.coordinator.city_id}-{prayer}-{moment.date().isoformat()}",
            )
            for day in self.coordinator.data.values()
            for prayer, moment in day.times.items()
        ]
        return sorted(events, key=lambda event: event.start)

    def _religious_events(self) -> list[CalendarEvent]:
        return [
            CalendarEvent(
                start=day.date,
                end=day.date + timedelta(days=1),
                summary=day.name,
                uid=f"religious-{day.date.isoformat()}-{day.name}",
            )
            for day in self.coordinator.religious_days
        ]

    @property
    def event(self) -> CalendarEvent | None:
        """Return the current or next prayer time."""
        now = dt_util.utcnow()
        return next(
            (event for event in self._prayer_events() if event.end > now), None
        )

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return the events within a time window."""
        events = [
            event
            for event in self._prayer_events()
            if event.end > start_date and event.start < end_date
        ]
        start_day = dt_util.as_local(start_date).date()
        end_day = dt_util.as_local(end_date).date()
        events += [
            event
            for event in self._religious_events()
            if event.end > start_day and event.start <= end_day
        ]
        return events
