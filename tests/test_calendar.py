"""Tests for the waste calendar parser."""

from __future__ import annotations

from datetime import date

from custom_components.waste_calendar.calendar import (
    classify_waste_type,
    format_collection_date,
    format_collection_state,
    parse_ics_calendar_data,
    parse_ics_collections,
)
from custom_components.waste_calendar.const import (
    WASTE_BIO,
    WASTE_PAPER,
    WASTE_RESIDUAL,
    WASTE_YELLOW,
)
from custom_components.waste_calendar.url import (
    normalize_ics_source,
    normalize_ics_url,
    source_display_name,
    source_unique_id,
)


SAMPLE_ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
SUMMARY:Biotonne
DTSTART;VALUE=DATE:20260601
END:VEVENT
BEGIN:VEVENT
SUMMARY:Biotonne
DTSTART;VALUE=DATE:20260603
END:VEVENT
BEGIN:VEVENT
SUMMARY:Papiertonne
DTSTART;VALUE=DATE:20260604
END:VEVENT
BEGIN:VEVENT
SUMMARY:Gelbe Tonne
DTSTART;TZID=Europe/Berlin:20260605T060000
END:VEVENT
BEGIN:VEVENT
SUMMARY:Restabfall
DTSTART:20260606T060000
END:VEVENT
END:VCALENDAR
"""


def test_parse_ics_collections_returns_next_collection_per_waste_type() -> None:
    """The parser should ignore past events and choose the next future date."""

    result = parse_ics_collections(SAMPLE_ICS, today=date(2026, 6, 2))

    assert result[WASTE_BIO] is not None
    assert result[WASTE_BIO].collection_date == date(2026, 6, 3)
    assert result[WASTE_PAPER] is not None
    assert result[WASTE_PAPER].collection_date == date(2026, 6, 4)
    assert result[WASTE_YELLOW] is not None
    assert result[WASTE_YELLOW].collection_date == date(2026, 6, 5)
    assert result[WASTE_RESIDUAL] is not None
    assert result[WASTE_RESIDUAL].collection_date == date(2026, 6, 6)


def test_parse_ics_calendar_data_returns_all_upcoming_events() -> None:
    """Calendar data should include every supported upcoming waste event."""

    result = parse_ics_calendar_data(SAMPLE_ICS, today=date(2026, 6, 2))

    assert [event.collection_date for event in result.events] == [
        date(2026, 6, 1),
        date(2026, 6, 3),
        date(2026, 6, 4),
        date(2026, 6, 5),
        date(2026, 6, 6),
    ]
    assert result.next_by_type[WASTE_PAPER].collection_date == date(2026, 6, 4)


def test_classify_waste_type_handles_common_names() -> None:
    """Common waste names should map to stable internal types."""

    assert classify_waste_type("Bioabfall") == WASTE_BIO
    assert classify_waste_type("Altpapier") == WASTE_PAPER
    assert classify_waste_type("Gelber Sack") == WASTE_YELLOW
    assert classify_waste_type("Schwarze Tonne") == WASTE_RESIDUAL


def test_format_collection_date_uses_german_order() -> None:
    """Display dates should be day-month-year for German users."""

    assert format_collection_date(date(2026, 6, 17)) == "17.06.2026"


def test_format_collection_state_shows_tomorrow_for_next_day() -> None:
    """The visible sensor state should call out tomorrow's collection."""

    assert format_collection_state(date(2026, 6, 3), today=date(2026, 6, 2)) == "Morgen"


def test_format_collection_state_shows_today_for_collection_day() -> None:
    """The visible sensor state should call out today's collection."""

    assert format_collection_state(date(2026, 6, 2), today=date(2026, 6, 2)) == "Heute"


def test_format_collection_state_keeps_date_for_later_collections() -> None:
    """Later collections should keep the existing date display."""

    assert format_collection_state(date(2026, 6, 17), today=date(2026, 6, 2)) == "17.06.2026"


def test_parse_ics_rejects_non_calendar_text() -> None:
    """Non-ICS content should fail validation."""

    try:
        parse_ics_collections("not a calendar", today=date(2026, 6, 2))
    except ValueError as err:
        assert str(err) == "not_ics"
    else:
        raise AssertionError("Expected ValueError")


def test_normalize_ics_url_accepts_webcal_links() -> None:
    """webcal links copied from calendar apps should be fetchable via HTTPS."""

    assert normalize_ics_url("webcal://example.com/calendar.ics") == (
        "https://example.com/calendar.ics"
    )


def test_inline_ics_sources_get_stable_ids_and_compact_display_names() -> None:
    """Inline ICS text should not be exposed as a long sensor source value."""

    inline_source = normalize_ics_source(f"  {SAMPLE_ICS}  ")

    assert source_display_name(inline_source) == "Inline ICS calendar"
    assert source_unique_id(inline_source).startswith("inline_ics_")


def test_inline_ics_sources_keep_multiline_calendar_content() -> None:
    """Pasted ICS file contents should survive trimming and remain parseable."""

    inline_source = normalize_ics_source(f"\r\n{SAMPLE_ICS}\r\n")

    assert inline_source.startswith("BEGIN:VCALENDAR")
    assert inline_source.endswith("END:VCALENDAR")
    assert parse_ics_collections(inline_source, today=date(2026, 6, 2))[WASTE_BIO]


def test_day_change_recalculates_next_collection_without_fetching() -> None:
    from custom_components.waste_calendar.calendar import calendar_data_for_day

    initial = parse_ics_calendar_data(SAMPLE_ICS, today=date(2026, 6, 1))
    updated = calendar_data_for_day(initial.events, date(2026, 6, 2))
    assert initial.next_by_type[WASTE_BIO].collection_date == date(2026, 6, 1)
    assert updated.next_by_type[WASTE_BIO].collection_date == date(2026, 6, 3)
    assert len(initial.events) == len(updated.events)


def test_timezone_conversion_and_invalid_dates() -> None:
    from zoneinfo import ZoneInfo

    calendar = """BEGIN:VCALENDAR
BEGIN:VEVENT
SUMMARY:Bioabfall
DTSTART:20260601T230000Z
END:VEVENT
BEGIN:VEVENT
SUMMARY:Papier
DTSTART;VALUE=DATE:20261340
END:VEVENT
END:VCALENDAR"""
    data = parse_ics_calendar_data(calendar, today=date(2026, 6, 1), local_timezone=ZoneInfo("Europe/Berlin"))
    assert data.next_by_type[WASTE_BIO].collection_date == date(2026, 6, 2)
    assert data.next_by_type[WASTE_PAPER] is None


def test_rejects_truncated_calendar() -> None:
    try:
        parse_ics_calendar_data("BEGIN:VCALENDAR")
    except ValueError:
        pass
    else:
        raise AssertionError("Expected ValueError")


def test_duplicate_events_are_collapsed() -> None:
    event = "BEGIN:VEVENT\nSUMMARY:Bioabfall\nDTSTART:20260601\nEND:VEVENT\n"
    data = parse_ics_calendar_data("BEGIN:VCALENDAR\n" + event * 2 + "END:VCALENDAR", today=date(2026, 6, 1))
    assert len(data.events) == 1


def test_all_day_event_range_overlap() -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from custom_components.waste_calendar.calendar import _overlaps_range

    zone = ZoneInfo("Europe/Berlin")
    day = date(2026, 3, 29)
    assert _overlaps_range(day, datetime(2026, 3, 29, 12, tzinfo=zone), datetime(2026, 3, 30, 0, tzinfo=zone))
    assert not _overlaps_range(day, datetime(2026, 3, 30, 0, tzinfo=zone), datetime(2026, 3, 31, 0, tzinfo=zone))


def test_alarm_summary_does_not_replace_event_summary() -> None:
    calendar = (
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Papiertonne\nDTSTART:20260601\n"
        "BEGIN:VALARM\nSUMMARY:Erinnerung\nEND:VALARM\nEND:VEVENT\nEND:VCALENDAR"
    )
    data = parse_ics_calendar_data(calendar, today=date(2026, 6, 1))
    assert [event.summary for event in data.events] == ["Papiertonne"]


def test_folded_lines_keep_spaces() -> None:
    calendar = (
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Gelbe \r\n Tonne\r\n"
        "DTSTART:20260601\r\nEND:VEVENT\r\nEND:VCALENDAR"
    )
    data = parse_ics_calendar_data(calendar, today=date(2026, 6, 1))
    assert data.events[0].summary == "Gelbe Tonne"


def test_decode_ics_file_handles_bom_and_legacy_encoding() -> None:
    from custom_components.waste_calendar.calendar import decode_ics_file

    assert decode_ics_file("\ufeffRestmüll".encode()) == "Restmüll"
    assert decode_ics_file("Restmüll".encode("cp1252")) == "Restmüll"


def test_carry_over_only_fills_the_gap_before_next_year() -> None:
    from custom_components.waste_calendar.calendar import (
        WasteCollection,
        carry_over_collections,
        parse_ics_collection_events,
    )

    def calendar(day: str) -> str:
        return f"BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Bio\nDTSTART:{day}\nEND:VEVENT\nEND:VCALENDAR"

    old = [
        WasteCollection(date(2026, 12, 1), "Papier", WASTE_PAPER),
        WasteCollection(date(2026, 12, 29), "Papier, Pappe; A\\B", WASTE_PAPER),
        WasteCollection(date(2027, 1, 5), "Papier", WASTE_PAPER),
    ]
    today = date(2026, 12, 25)
    merged = carry_over_collections(calendar("20270104"), old, today)
    events = parse_ics_collection_events(merged, today=today)
    assert [event.collection_date for event in events] == [date(2026, 12, 29), date(2027, 1, 4)]
    assert events[0].summary == old[1].summary
    # A corrected file for the current year replaces everything.
    assert carry_over_collections(calendar("20261230"), old, today) == calendar("20261230")


def recurring(*lines: str, start: str = "DTSTART;VALUE=DATE:20260601") -> list[date]:
    """Return the dates of one recurring event as seen on 2 June 2026."""
    from zoneinfo import ZoneInfo

    body = "\n".join(("BEGIN:VEVENT", "UID:1", "SUMMARY:Bio", start, *lines, "END:VEVENT"))
    data = parse_ics_calendar_data(
        f"BEGIN:VCALENDAR\n{body}\nEND:VCALENDAR",
        today=date(2026, 6, 2),
        local_timezone=ZoneInfo("Europe/Berlin"),
    )
    return [event.collection_date for event in data.events]


def test_recurring_event_with_exceptions_and_extra_dates() -> None:
    assert recurring(
        "RRULE:FREQ=WEEKLY;INTERVAL=2;COUNT=4",
        "EXDATE;VALUE=DATE:20260615,20260629",
        "EXDATE;VALUE=DATE:20260713",
        "RDATE;VALUE=DATE:20260616",
    ) == [date(2026, 6, 1), date(2026, 6, 16)]


def test_recurring_event_until_is_inclusive() -> None:
    expected = [date(2026, 6, 1), date(2026, 6, 8), date(2026, 6, 15)]
    assert recurring("RRULE:FREQ=WEEKLY;UNTIL=20260615") == expected
    assert (
        recurring(
            "RRULE:FREQ=WEEKLY;UNTIL=20260615T040000Z",
            start="DTSTART;TZID=Europe/Berlin:20260601T060000",
        )
        == expected
    )
    # 22:30 UTC is already the next day in Germany.
    assert recurring(
        "RRULE:FREQ=WEEKLY;BYDAY=SU;COUNT=2", start="DTSTART:20260531T223000Z"
    ) == [date(2026, 6, 1), date(2026, 6, 8)]


def test_endless_and_invalid_rules_stay_bounded() -> None:
    endless = recurring("RRULE:FREQ=WEEKLY")
    assert date(2028, 5, 1) in endless
    assert endless[-1] <= date(2028, 6, 2)
    for rule in ("FREQ=SECONDLY", "FREQ=WEEKLY;INTERVAL=0", "FREQ=WEEKLY;BYDAY=XX", "kaputt"):
        assert recurring(f"RRULE:{rule}") == [date(2026, 6, 1)]


def test_moved_and_cancelled_occurrences() -> None:
    calendar = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:1
SUMMARY:Bio
DTSTART;VALUE=DATE:20260601
RRULE:FREQ=WEEKLY;COUNT=3
END:VEVENT
BEGIN:VEVENT
UID:1
SUMMARY:Bio
RECURRENCE-ID;VALUE=DATE:20260608
DTSTART;VALUE=DATE:20260609
END:VEVENT
BEGIN:VEVENT
UID:1
SUMMARY:Bio
STATUS:CANCELLED
RECURRENCE-ID;VALUE=DATE:20260615
DTSTART;VALUE=DATE:20260615
END:VEVENT
END:VCALENDAR"""
    data = parse_ics_calendar_data(calendar, today=date(2026, 6, 1))
    assert [e.collection_date for e in data.events] == [date(2026, 6, 1), date(2026, 6, 9)]


def test_unknown_timezone_keeps_the_event() -> None:
    assert recurring(start="DTSTART;TZID=W. Europe Standard Time:20260601T060000") == [
        date(2026, 6, 1)
    ]
