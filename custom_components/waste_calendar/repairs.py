"""Import a new calendar directly from the Home Assistant repairs dialog."""

from __future__ import annotations

from typing import Any

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
import voluptuous as vol

from .const import CONF_ICS_FILE
from .importer import (
    FILE_SCHEMA,
    SourceError,
    async_import_upload,
    async_replace_source,
)


class ImportCalendarRepairFlow(RepairsFlow):
    """Ask for the new ICS file."""

    def __init__(self, entry_id: str, last_date: str) -> None:
        """Remember which entry needs a new calendar."""

        self._entry_id = entry_id
        self._last_date = last_date

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Start with the file form."""

        return await self.async_step_file()

    async def async_step_file(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Import the uploaded file."""

        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return self.async_abort(reason="entry_not_found")

        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                source = await async_import_upload(self.hass, user_input[CONF_ICS_FILE])
            except SourceError as err:
                errors["base"] = err.key
            else:
                if not async_replace_source(self.hass, entry, source):
                    return self.async_abort(reason="already_configured")
                return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="file",
            data_schema=vol.Schema(FILE_SCHEMA),
            errors=errors,
            description_placeholders={
                "name": entry.title,
                "last_date": self._last_date,
            },
        )


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create the flow for the calendar hint."""

    data = data or {}
    return ImportCalendarRepairFlow(str(data.get("entry_id")), str(data.get("last_date", "–")))
