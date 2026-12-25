"""Sensor platform for the waste calendar integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_CALENDAR_END,
    ATTR_DAYS_UNTIL,
    ATTR_IS_TODAY,
    ATTR_IS_TOMORROW,
    ATTR_NEXT_COLLECTION,
    ATTR_SOURCE,
    ATTR_SUMMARY,
    ATTR_TODAY,
    ATTR_TOMORROW,
    ATTR_WASTE_TYPE,
    CONF_ICS_URL,
    DOMAIN,
    WASTE_TYPE_ENTITY_IDS,
    WASTE_TYPE_ICONS,
    WASTE_TYPE_NAMES,
    WASTE_TYPES,
)
from .calendar import WasteCollection, format_collection_state, waste_types_on
from .coordinator import WasteCalendarCoordinator
from .url import source_display_name


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up waste collection sensors."""

    coordinator: WasteCalendarCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            *(WasteCalendarSensor(coordinator, entry, waste_type) for waste_type in WASTE_TYPES),
            NextCollectionSensor(coordinator, entry),
        ]
    )


class WasteCalendarSensor(CoordinatorEntity[WasteCalendarCoordinator], SensorEntity):
    """Sensor for one waste collection type."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: WasteCalendarCoordinator,
        entry: ConfigEntry,
        waste_type: str,
    ) -> None:
        """Initialize the sensor."""

        super().__init__(coordinator)
        self._entry = entry
        self._waste_type = waste_type
        self.entity_description = SensorEntityDescription(
            key=waste_type,
            name=WASTE_TYPE_NAMES[waste_type],
            icon=WASTE_TYPE_ICONS[waste_type],
        )
        self._attr_unique_id = f"{entry.entry_id}_{waste_type}"
        self._attr_suggested_object_id = WASTE_TYPE_ENTITY_IDS[waste_type]

    @property
    def native_value(self) -> str | None:
        """Return the next collection state for Home Assistant tiles."""

        collection = self.coordinator.data.next_by_type.get(self._waste_type)
        if collection is None:
            return None
        return format_collection_state(collection.collection_date, today=dt_util.now().date())

    @property
    def available(self) -> bool:
        """Return if entity is available."""

        return super().available and self.coordinator.data is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra attributes for dashboard cards and automations."""

        collection = self.coordinator.data.next_by_type.get(self._waste_type)
        attrs: dict[str, Any] = {
            ATTR_WASTE_TYPE: WASTE_TYPE_NAMES[self._waste_type],
            ATTR_SOURCE: source_display_name(self._entry.data[CONF_ICS_URL]),
        }
        if collection is None:
            attrs.update(
                {
                    ATTR_DAYS_UNTIL: None,
                    ATTR_IS_TODAY: False,
                    ATTR_IS_TOMORROW: False,
                    ATTR_NEXT_COLLECTION: None,
                    ATTR_SUMMARY: None,
                }
            )
            return attrs

        today = dt_util.now().date()
        days_until = (collection.collection_date - today).days
        attrs.update(
            {
                ATTR_DAYS_UNTIL: days_until,
                ATTR_IS_TODAY: days_until == 0,
                ATTR_IS_TOMORROW: days_until == 1,
                ATTR_NEXT_COLLECTION: collection.collection_date.isoformat(),
                ATTR_SUMMARY: collection.summary,
            }
        )
        return attrs


class NextCollectionSensor(CoordinatorEntity[WasteCalendarCoordinator], SensorEntity):
    """Sensor for the next collection across all waste types."""

    _attr_has_entity_name = True
    _attr_name = "Nächste Abholung"
    _attr_icon = "mdi:trash-can-clock-outline"

    def __init__(self, coordinator: WasteCalendarCoordinator, entry: ConfigEntry) -> None:
        """Initialize the sensor."""

        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_next"
        # Home Assistant would otherwise turn "ä" into "a".
        self.entity_id = "sensor.naechste_abholung"

    @property
    def _next(self) -> WasteCollection | None:
        """Return the next collection of any type."""

        upcoming = [item for item in self.coordinator.data.next_by_type.values() if item]
        return min(upcoming, key=lambda item: item.collection_date, default=None)

    @property
    def native_value(self) -> str | None:
        """Return the state in the same format as the other sensors."""

        if (collection := self._next) is None:
            return None
        return format_collection_state(collection.collection_date, today=dt_util.now().date())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return what is collected next, today and tomorrow."""

        events = self.coordinator.data.events
        today = dt_util.now().date()

        def names(day) -> list[str]:
            return [WASTE_TYPE_NAMES[waste_type] for waste_type in waste_types_on(events, day)]

        next_date = collection.collection_date if (collection := self._next) else None
        # Today and tomorrow are independent: both can have a collection.
        names_today = names(today)
        names_tomorrow = names(today + timedelta(days=1))
        return {
            ATTR_WASTE_TYPE: ", ".join(names(next_date)) if next_date else None,
            ATTR_NEXT_COLLECTION: next_date.isoformat() if next_date else None,
            ATTR_DAYS_UNTIL: (next_date - today).days if next_date else None,
            ATTR_IS_TODAY: bool(names_today),
            ATTR_IS_TOMORROW: bool(names_tomorrow),
            ATTR_TODAY: names_today,
            ATTR_TOMORROW: names_tomorrow,
            ATTR_CALENDAR_END: events[-1].collection_date.isoformat() if events else None,
            ATTR_SOURCE: source_display_name(self._entry.data[CONF_ICS_URL]),
        }
