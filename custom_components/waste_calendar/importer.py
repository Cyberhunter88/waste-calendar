"""Read, check and replace calendar sources for config and repair flows."""

from __future__ import annotations

from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .calendar import (
    carry_over_collections,
    decode_ics_file,
    parse_ics_collection_events,
)
from .const import CONF_ICS_FILE, CONF_ICS_URL, DOMAIN, MAX_ICS_FILE_SIZE
from .url import is_inline_ics, normalize_ics_source, source_unique_id

FILE_SCHEMA = {
    vol.Required(CONF_ICS_FILE): selector.FileSelector(
        selector.FileSelectorConfig(accept=".ics,text/calendar")
    ),
}


class SourceError(Exception):
    """The calendar source cannot be used; key is the translated error."""

    def __init__(self, key: str) -> None:
        """Store the translation key of the error."""

        super().__init__(key)
        self.key = key


def _read_uploaded_ics(hass: HomeAssistant, file_id: str) -> str:
    """Read an uploaded ICS file. Must run in the executor."""

    try:
        with process_uploaded_file(hass, file_id) as path:
            if path.stat().st_size > MAX_ICS_FILE_SIZE:
                raise SourceError("file_too_large")
            return normalize_ics_source(decode_ics_file(path.read_bytes()))
    except (OSError, ValueError) as err:
        raise SourceError("upload_failed") from err


async def async_import_upload(hass: HomeAssistant, file_id: str) -> str:
    """Return the checked content of an uploaded ICS file."""

    source = await hass.async_add_executor_job(_read_uploaded_ics, hass, file_id)
    validate_ics(source, require_upcoming=True)
    return source


def validate_ics(ics_text: str, *, require_upcoming: bool) -> None:
    """Check that the calendar contains usable waste collections."""

    now = dt_util.now()
    try:
        events = parse_ics_collection_events(
            ics_text, today=now.date(), local_timezone=now.tzinfo, include_past=True
        )
    except ValueError as err:
        raise SourceError("invalid_calendar") from err
    if not events:
        raise SourceError("no_collections")
    if require_upcoming and events[-1].collection_date < now.date():
        raise SourceError("only_past_collections")


@callback
def async_replace_source(hass: HomeAssistant, entry: ConfigEntry, source: str) -> bool:
    """Replace the calendar of an entry; return False if another entry uses it."""

    unique_id = source_unique_id(source)
    if any(
        other.unique_id == unique_id and other.entry_id != entry.entry_id
        for other in hass.config_entries.async_entries(DOMAIN)
    ):
        return False

    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if is_inline_ics(source) and coordinator is not None:
        now = dt_util.now()
        source = carry_over_collections(source, coordinator.data.events, now.date(), now.tzinfo)

    hass.config_entries.async_update_entry(
        entry, unique_id=unique_id, data={**entry.data, CONF_ICS_URL: source}
    )
    # A loaded entry reloads itself through its update listener.
    if not entry.update_listeners:
        hass.config_entries.async_schedule_reload(entry.entry_id)
    return True
