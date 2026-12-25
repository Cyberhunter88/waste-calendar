"""ICS parsing helpers for the waste calendar integration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from hashlib import sha256
import re
import unicodedata
from zoneinfo import ZoneInfo

from dateutil.rrule import rrulestr

from .const import (
    DOMAIN,
    WASTE_TYPE_KEYWORDS,
    WASTE_TYPE_NAMES,
    WASTE_TYPES,
)

# Recurring events are expanded for this range around today.
RECURRENCE_PAST = timedelta(days=366)
RECURRENCE_FUTURE = timedelta(days=731)
RECURRENCE_FREQUENCIES = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")

# Property name -> list of (value, time zone id)
IcsEvent = dict[str, list[tuple[str, str | None]]]


@dataclass(frozen=True, slots=True)
class WasteCollection:
    """A normalized waste collection event."""

    collection_date: date
    summary: str
    waste_type: str


@dataclass(frozen=True, slots=True)
class WasteCalendarData:
    """Parsed waste collections for sensors and calendar entities."""

    next_by_type: dict[str, WasteCollection | None]
    events: list[WasteCollection]


def waste_types_on(events: list[WasteCollection], day: date) -> list[str]:
    """Return the waste types collected on a day in their usual order."""

    found = {event.waste_type for event in events if event.collection_date == day}
    return [waste_type for waste_type in WASTE_TYPES if waste_type in found]


def format_collection_date(collection_date: date) -> str:
    """Return a German display date for Home Assistant sensor states."""

    return collection_date.strftime("%d.%m.%Y")


def format_collection_state(collection_date: date, today: date | None = None) -> str:
    """Return the sensor state shown in Home Assistant tiles."""

    today = today or date.today()
    days_until = (collection_date - today).days
    if days_until == 0:
        return "Heute"
    if days_until == 1:
        return "Morgen"
    return format_collection_date(collection_date)


def parse_ics_calendar_data(ics_text: str, today: date | None = None, local_timezone: tzinfo | None = None) -> WasteCalendarData:
    """Return all collection events and the next collection per type."""

    events = parse_ics_collection_events(ics_text, today=today, local_timezone=local_timezone, include_past=True)
    return calendar_data_for_day(events, today or date.today())


def calendar_data_for_day(events: list[WasteCollection], today: date) -> WasteCalendarData:
    """Recalculate the next collections without fetching the feed again."""
    next_by_type: dict[str, WasteCollection | None] = {waste_type: None for waste_type in WASTE_TYPES}

    for collection in events:
        if collection.collection_date < today:
            continue
        current = next_by_type[collection.waste_type]
        if current is None or collection.collection_date < current.collection_date:
            next_by_type[collection.waste_type] = collection

    return WasteCalendarData(next_by_type=next_by_type, events=events)


def parse_ics_collections(ics_text: str, today: date | None = None) -> dict[str, WasteCollection | None]:
    """Return the next collection per waste type from raw ICS content."""

    return parse_ics_calendar_data(ics_text, today=today).next_by_type


def parse_ics_collection_events(
    ics_text: str, today: date | None = None, local_timezone: tzinfo | None = None,
    include_past: bool = False,
) -> list[WasteCollection]:
    """Return all upcoming collection events from raw ICS content."""

    if not ics_text or "BEGIN:VCALENDAR" not in ics_text or "END:VCALENDAR" not in ics_text:
        raise ValueError("not_ics")

    today = today or date.today()
    collections: list[WasteCollection] = []

    parsed_events = _iter_events(ics_text)
    # A changed or cancelled occurrence replaces the one from the series.
    replaced = {
        (_first(event, "UID"), day)
        for event in parsed_events
        if "UID" in event
        for day in _property_dates(event, "RECURRENCE-ID", local_timezone)
    }

    for event in parsed_events:
        if (_first(event, "STATUS") or "").upper() == "CANCELLED":
            continue
        summary = _first(event, "SUMMARY") or ""
        waste_type = classify_waste_type(summary)
        if waste_type is None:
            continue

        days = _event_dates(event, today, local_timezone)
        if "RECURRENCE-ID" not in event:
            days = {day for day in days if (_first(event, "UID"), day) not in replaced}
        collections.extend(
            WasteCollection(day, summary, waste_type)
            for day in days
            if include_past or day >= today
        )

    return sorted(set(collections), key=lambda collection: (collection.collection_date, collection.waste_type, collection.summary))


def decode_ics_file(content: bytes) -> str:
    """Decode an ICS file, tolerating a BOM and legacy Windows exports."""

    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("latin-1")


def carry_over_collections(
    ics_text: str,
    previous: list[WasteCollection],
    today: date,
    local_timezone: tzinfo | None = None,
) -> str:
    """Keep this year's remaining collections when importing next year's file.

    Otherwise importing the new calendar in December would drop the last
    collections of the old one.
    """

    new_events = parse_ics_collection_events(ics_text, today=today, local_timezone=local_timezone, include_past=True)
    if not new_events or new_events[0].collection_date.year <= today.year:
        return ics_text

    first_new_date = new_events[0].collection_date
    kept = "".join(
        "BEGIN:VEVENT\n"
        f"DTSTART;VALUE=DATE:{collection.collection_date:%Y%m%d}\n"
        f"SUMMARY:{_escape_ics_text(collection.summary)}\n"
        "END:VEVENT\n"
        for collection in previous
        if today <= collection.collection_date < first_new_date
    )
    head, end, tail = ics_text.rpartition("END:VCALENDAR")
    return f"{head}{kept}{end}{tail}"


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Set up the optional Home Assistant calendar entity."""

    from homeassistant.components.calendar import CalendarEntity, CalendarEvent
    from homeassistant.helpers.update_coordinator import CoordinatorEntity

    class WasteCalendarEntity(
        CoordinatorEntity,
        CalendarEntity,
    ):
        """Calendar containing all upcoming waste collection appointments."""

        _attr_has_entity_name = True
        _attr_name = "Abfalltermine"
        _attr_icon = "mdi:calendar-recycle"

        def __init__(self) -> None:
            """Initialize the calendar entity."""

            super().__init__(hass.data[DOMAIN][entry.entry_id])
            self._attr_unique_id = f"{entry.entry_id}_calendar"
            self._attr_suggested_object_id = "abfalltermine"

        @property
        def event(self):
            """Return the current or next upcoming waste collection event."""

            collection = _next_collection(self.coordinator.data.events)
            if collection is None:
                return None
            return _calendar_event(CalendarEvent, collection)

        async def async_get_events(self, hass, start_date, end_date):
            """Return waste collection events within a datetime range."""

            return [
                _calendar_event(CalendarEvent, collection)
                for collection in self.coordinator.data.events
                if _overlaps_range(collection.collection_date, start_date, end_date)
            ]

    async_add_entities([WasteCalendarEntity()])


def _next_collection(events: list[WasteCollection]) -> WasteCollection | None:
    from homeassistant.util import dt as dt_util

    today = dt_util.now().date()
    for collection in events:
        if collection.collection_date >= today:
            return collection
    return None


def _overlaps_range(collection_date: date, start: datetime, end: datetime) -> bool:
    """Return whether the all-day event overlaps the requested interval."""
    event_start = datetime.combine(collection_date, time.min, start.tzinfo)
    event_end = datetime.combine(collection_date + timedelta(days=1), time.min, start.tzinfo)
    return event_start < end and event_end > start


def _calendar_event(calendar_event_cls, collection: WasteCollection):
    end_date = collection.collection_date + timedelta(days=1)
    waste_type_name = WASTE_TYPE_NAMES[collection.waste_type]
    return calendar_event_cls(
        start=collection.collection_date,
        end=end_date,
        summary=waste_type_name,
        description=collection.summary,
        uid=f"{collection.waste_type}-{collection.collection_date.isoformat()}-{sha256(collection.summary.encode()).hexdigest()[:12]}",
    )


def classify_waste_type(summary: str) -> str | None:
    """Classify an event summary into one of the supported waste types."""

    normalized = _normalize_text(summary)
    for waste_type, keywords in WASTE_TYPE_KEYWORDS.items():
        if any(keyword in normalized for keyword in keywords):
            return waste_type
    return None


def _iter_events(ics_text: str) -> list[IcsEvent]:
    events: list[IcsEvent] = []
    current: IcsEvent | None = None
    nested = 0

    for line in _unfold_ics_lines(ics_text):
        if line == "BEGIN:VEVENT":
            current = {}
            nested = 0
            continue
        if line == "END:VEVENT":
            if current is not None:
                events.append(current)
            current = None
            continue
        if current is None or ":" not in line:
            continue
        # Nested components such as VALARM have their own SUMMARY.
        if line.startswith("BEGIN:"):
            nested += 1
            continue
        if line.startswith("END:"):
            nested -= 1
            continue
        if nested > 0:
            continue

        raw_name, value = line.split(":", 1)
        name, *parameters = raw_name.split(";")
        timezone_id = next(
            (item[5:].strip('"') for item in parameters if item.upper().startswith("TZID=")),
            None,
        )
        current.setdefault(name.upper(), []).append(
            (_unescape_ics_text(value.strip()), timezone_id)
        )

    return events


def _unfold_ics_lines(ics_text: str) -> list[str]:
    lines: list[str] = []
    for raw_line in ics_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw_line.startswith((" ", "\t")) and lines:
            lines[-1] += raw_line[1:]
        elif raw_line:
            lines.append(raw_line)
    return [line.strip() for line in lines]


def _first(event: IcsEvent, name: str) -> str | None:
    return event[name][0][0] if name in event else None


def _parse_datetime(value: str, timezone_id: str | None = None) -> datetime | None:
    """Parse an ICS date or date-time; dates and floating times stay naive."""

    is_utc = value.endswith("Z")
    raw_value = value[:-1] if is_utc else value
    formats = {8: "%Y%m%d", 13: "%Y%m%dT%H%M", 15: "%Y%m%dT%H%M%S"}
    try:
        parsed = datetime.strptime(raw_value, formats[len(raw_value)])
    except (KeyError, ValueError):
        return None
    if is_utc:
        return parsed.replace(tzinfo=timezone.utc)
    if timezone_id and len(raw_value) > 8:
        try:
            return parsed.replace(tzinfo=ZoneInfo(timezone_id))
        except (KeyError, OSError, ValueError):
            # Outlook uses names such as "W. Europe Standard Time": keep local time.
            return parsed
    return parsed


def _local_date(value: datetime, local_timezone: tzinfo | None) -> date:
    if value.tzinfo and local_timezone:
        value = value.astimezone(local_timezone)
    return value.date()


def _property_dates(event: IcsEvent, name: str, local_timezone: tzinfo | None) -> set[date]:
    """Return all dates of a property such as EXDATE, which may hold lists."""

    return {
        _local_date(parsed, local_timezone)
        for values, timezone_id in event.get(name, [])
        for value in values.split(",")
        if (parsed := _parse_datetime(value.strip(), timezone_id)) is not None
    }


def _event_dates(event: IcsEvent, today: date, local_timezone: tzinfo | None) -> set[date]:
    """Return every collection date of a single or recurring event."""

    if "DTSTART" not in event:
        return set()
    start = _parse_datetime(*event["DTSTART"][0])
    if start is None:
        return set()

    days = {_local_date(start, local_timezone)}
    for rule, _ in event.get("RRULE", []):
        days.update(
            _local_date(occurrence, local_timezone)
            for occurrence in _expand_rule(rule, start, today, local_timezone)
        )
    days |= _property_dates(event, "RDATE", local_timezone)
    return days - _property_dates(event, "EXDATE", local_timezone)


def _expand_rule(
    rule: str, start: datetime, today: date, local_timezone: tzinfo | None
) -> list[datetime]:
    """Expand a recurrence rule in the time zone of the event."""

    parts = dict(part.split("=", 1) for part in rule.upper().split(";") if "=" in part)
    # Only the date matters; this also keeps the number of occurrences small.
    for name in ("BYHOUR", "BYMINUTE", "BYSECOND"):
        parts.pop(name, None)
    interval = parts.get("INTERVAL", "1")
    if parts.get("FREQ") not in RECURRENCE_FREQUENCIES or not interval.isdecimal() or int(interval) < 1:
        return []

    if "UNTIL" in parts:
        until = _parse_datetime(parts["UNTIL"])
        if until is None:
            return []
        if len(parts["UNTIL"]) == 8:
            until = datetime.combine(until, time.max)
        elif until.tzinfo:
            until = until.astimezone(start.tzinfo or local_timezone)
        parts["UNTIL"] = until.strftime("%Y%m%dT%H%M%S")

    midnight = datetime.combine(today, time.min)
    try:
        occurrences = rrulestr(
            ";".join(f"{name}={value}" for name, value in parts.items()),
            dtstart=start.replace(tzinfo=None),
        ).between(midnight - RECURRENCE_PAST, midnight + RECURRENCE_FUTURE, inc=True)
    except (KeyError, TypeError, ValueError):
        return []
    return [occurrence.replace(tzinfo=start.tzinfo) for occurrence in occurrences]


def _normalize_text(value: str) -> str:
    value = value.casefold()
    value = unicodedata.normalize("NFKD", value)
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.replace("ß", "ss")
    return re.sub(r"\s+", " ", value)


def _escape_ics_text(value: str) -> str:
    return (
        value.replace("\\", r"\\")
        .replace("\n", r"\n")
        .replace(",", r"\,")
        .replace(";", r"\;")
    )


def _unescape_ics_text(value: str) -> str:
    return (
        value.replace(r"\n", "\n")
        .replace(r"\N", "\n")
        .replace(r"\,", ",")
        .replace(r"\;", ";")
        .replace(r"\\", "\\")
    )
