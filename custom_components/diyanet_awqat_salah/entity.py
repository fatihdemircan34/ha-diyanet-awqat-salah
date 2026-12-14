"""Base entity for Diyanet Awqat Salah."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import AwqatSalahCoordinator


class AwqatSalahEntity(CoordinatorEntity[AwqatSalahCoordinator]):
    """Common device info and naming."""

    _attr_has_entity_name = True
    _attr_attribution = "Diyanet İşleri Başkanlığı"

    def __init__(self, coordinator: AwqatSalahCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name=coordinator.city_name,
            manufacturer=MANUFACTURER,
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://awqatsalah.diyanet.gov.tr",
        )
