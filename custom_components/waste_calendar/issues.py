"""Tell the user when a new calendar is needed."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from .calendar import WasteCollection, format_collection_date
from .const import CONF_ICS_URL, DOMAIN, EXPIRY_WARNING_DAYS
from .url import is_inline_ics

ISSUE_CALENDAR_ENDING = "calendar_ending"


def _issue_id(entry: ConfigEntry) -> str:
    return f"{ISSUE_CALENDAR_ENDING}_{entry.entry_id}"


@callback
def async_update_issue(hass: HomeAssistant, entry: ConfigEntry, events: list[WasteCollection]) -> None:
    """Create or remove the hint that the calendar is running out."""

    # A URL can deliver new dates by itself, so only warn once it is empty.
    days = EXPIRY_WARNING_DAYS if is_inline_ics(entry.data[CONF_ICS_URL]) else 0
    last_date = events[-1].collection_date if events else None
    if last_date is not None and last_date >= dt_util.now().date() + timedelta(days=days):
        async_delete_issue(hass, entry)
        return

    last_date_text = format_collection_date(last_date) if last_date else "–"
    ir.async_create_issue(
        hass,
        DOMAIN,
        _issue_id(entry),
        data={"entry_id": entry.entry_id, "last_date": last_date_text},
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_CALENDAR_ENDING,
        translation_placeholders={"name": entry.title},
    )


@callback
def async_delete_issue(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the hint."""

    ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))
