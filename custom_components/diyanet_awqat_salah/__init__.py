"""The Diyanet Awqat Salah (prayer times) integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import AwqatSalahConfigEntry, AwqatSalahCoordinator

PLATFORMS: list[Platform] = [Platform.BUTTON, Platform.CALENDAR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: AwqatSalahConfigEntry) -> bool:
    """Set up Diyanet Awqat Salah from a config entry."""
    coordinator = AwqatSalahCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_options_updated(
    hass: HomeAssistant, entry: AwqatSalahConfigEntry
) -> None:
    """Reload so that the scheduler picks up the new options."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AwqatSalahConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_shutdown()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: AwqatSalahConfigEntry) -> None:
    """Remove the cached data of a deleted entry."""
    await AwqatSalahCoordinator(hass, entry).async_remove_store()
