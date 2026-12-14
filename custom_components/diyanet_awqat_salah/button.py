"""Button to test the notification targets."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AwqatSalahConfigEntry
from .entity import AwqatSalahEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AwqatSalahConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the button."""
    async_add_entities([TestNotificationButton(entry.runtime_data, "test_notification")])


class TestNotificationButton(AwqatSalahEntity, ButtonEntity):
    """Send a test notification to the configured targets."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_press(self) -> None:
        """Handle the button press."""
        await self.coordinator.async_send_test_notification()
