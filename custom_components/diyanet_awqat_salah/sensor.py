"""Sensors for Diyanet Awqat Salah."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import PRAYERS
from .coordinator import AwqatSalahConfigEntry, AwqatSalahCoordinator
from .entity import AwqatSalahEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AwqatSalahConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        PrayerTimeSensor(coordinator, prayer) for prayer in PRAYERS
    ]
    entities += [
        NextPrayerSensor(coordinator, "next_prayer"),
        NextPrayerTimeSensor(coordinator, "next_prayer_time"),
        HijriDateSensor(coordinator, "hijri_date"),
    ]
    async_add_entities(entities)


class PrayerTimeSensor(AwqatSalahEntity, SensorEntity):
    """Today's time of one prayer."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: AwqatSalahCoordinator, prayer: str) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, prayer)
        self._prayer = prayer

    @property
    def native_value(self) -> datetime | None:
        """Return the prayer time."""
        today = self.coordinator.today
        return today.times.get(self._prayer) if today else None


class NextPrayerSensor(AwqatSalahEntity, SensorEntity):
    """Which prayer is next."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(PRAYERS)

    @property
    def native_value(self) -> str | None:
        """Return the key of the next prayer."""
        upcoming = self.coordinator.next_prayer()
        return upcoming[0] if upcoming else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the time of the next prayer."""
        upcoming = self.coordinator.next_prayer()
        return {"time": upcoming[1].isoformat()} if upcoming else None


class NextPrayerTimeSensor(AwqatSalahEntity, SensorEntity):
    """When the next prayer starts."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        """Return the time of the next prayer."""
        upcoming = self.coordinator.next_prayer()
        return upcoming[1] if upcoming else None


class HijriDateSensor(AwqatSalahEntity, SensorEntity):
    """Today's Hijri date."""

    @property
    def native_value(self) -> str | None:
        """Return the Hijri date."""
        today = self.coordinator.today
        return today.hijri_date if today else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra details of the day."""
        today = self.coordinator.today
        if not today:
            return None
        return {
            "hijri_date_short": today.hijri_date_short,
            "qibla_time": today.qibla_time,
            "moon_image": today.moon_url,
        }
