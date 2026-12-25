"""Run the setup, re-import and options dialogs against real Home Assistant."""

from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path
from uuid import uuid4

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.components.file_upload import DOMAIN as FILE_UPLOAD_DOMAIN
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.waste_calendar.const import DOMAIN

URL = "https://example.com/calendar.ics"
TRANSLATIONS = Path(__file__).parents[1] / "custom_components" / DOMAIN / "translations"


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    """Allow loading the integration from this repository."""


def make_ics(*events: tuple[str, int]) -> str:
    """Build a calendar from (summary, days from today) pairs."""
    today = dt_util.now().date()
    body = "".join(
        f"BEGIN:VEVENT\r\nSUMMARY:{summary}\r\n"
        f"DTSTART;VALUE=DATE:{today + timedelta(days=days):%Y%m%d}\r\nEND:VEVENT\r\n"
        for summary, days in events
    )
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{body}END:VCALENDAR\r\n"


async def upload(hass, hass_client, content: str | bytes) -> str:
    """Upload a file through the same HTTP endpoint as the frontend."""
    import aiohttp

    # Depending on the plugin order, the test server rejects new routes once it is
    # running, so register everything first. Home Assistant itself allows them.
    for component in (FILE_UPLOAD_DOMAIN, "calendar", "repairs"):
        assert await async_setup_component(hass, component, {})
    client = await hass_client()
    form = aiohttp.FormData()
    data = content.encode() if isinstance(content, str) else content
    form.add_field("file", data, filename="abfall.ics", content_type="text/calendar")
    response = await client.post("/api/file_upload", data=form)
    assert response.status == 200
    return (await response.json())["file_id"]


async def open_step(hass, step: str, entry: MockConfigEntry | None = None):
    """Open the dialog and choose a menu item."""
    context = {"source": "user"}
    if entry:
        context = {"source": "reconfigure", "entry_id": entry.entry_id}
    result = await hass.config_entries.flow.async_init(DOMAIN, context=context)
    assert result["type"] == "menu"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


async def add_entry(hass, source: str) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="old", data={"ics_url": source, "enable_calendar": True}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_import_file(hass, hass_client) -> None:
    file_id = await upload(hass, hass_client, make_ics(("Biotonne", 1), ("Restabfall", 0)))
    result = await open_step(hass, "file")
    assert "scan_interval_hours" not in result["data_schema"].schema
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"ics_file": file_id, "name": "Zuhause"}
    )
    await hass.async_block_till_done()

    assert result["type"] == "create_entry"
    assert result["title"] == "Zuhause"
    assert "ics_file" not in result["data"]
    assert hass.states.get("sensor.bioabfall").state == "Morgen"
    assert hass.states.get("sensor.restmuell").state == "Heute"
    assert hass.states.get("calendar.abfalltermine") is not None

    coordinator = hass.data[DOMAIN][result["result"].entry_id]
    assert coordinator.update_interval is None


@pytest.mark.parametrize(
    ("content", "error"),
    [
        ("kein Kalender", "invalid_calendar"),
        (make_ics(("Stadtfest", 3)), "no_collections"),
        (make_ics(("Biotonne", -3)), "only_past_collections"),
        (b"x" * (1024 * 1024 + 1), "file_too_large"),
    ],
    ids=["no-ics", "no-waste", "past", "large"],
)
async def test_bad_file_can_be_retried(hass, hass_client, content, error) -> None:
    file_id = await upload(hass, hass_client, content)
    result = await open_step(hass, "file")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"ics_file": file_id})
    assert result["errors"] == {"base": error}

    file_id = await upload(hass, hass_client, make_ics(("Biotonne", 1)))
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"ics_file": file_id})
    assert result["type"] == "create_entry"


async def test_expired_upload(hass) -> None:
    result = await open_step(hass, "file")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"ics_file": str(uuid4())}
    )
    assert result["errors"] == {"base": "upload_failed"}


async def test_same_file_is_not_added_twice(hass, hass_client) -> None:
    content = make_ics(("Biotonne", 1))
    for expected in ("create_entry", "abort"):
        file_id = await upload(hass, hass_client, content)
        result = await open_step(hass, "file")
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"ics_file": file_id}
        )
        assert result["type"] == expected
        await hass.async_block_till_done()
    assert result["reason"] == "already_configured"


async def test_url_setup(hass, aioclient_mock) -> None:
    aioclient_mock.get(URL, text=make_ics(("Papiertonne", 1)))
    result = await open_step(hass, "url")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"ics_url": "webcal://example.com/calendar.ics"}
    )
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    assert result["data"]["ics_url"] == URL
    assert hass.states.get("sensor.papier").state == "Morgen"


async def test_url_error(hass, aioclient_mock) -> None:
    aioclient_mock.get(URL, status=404)
    result = await open_step(hass, "url")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"ics_url": URL})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_reimport_keeps_entities_and_reloads(hass, hass_client, caplog) -> None:
    entry = await add_entry(hass, make_ics(("Biotonne", 0)))
    assert hass.states.get("sensor.bioabfall").state == "Heute"

    file_id = await upload(hass, hass_client, make_ics(("Biotonne", 1)))
    result = await open_step(hass, "file", entry)
    assert list(result["data_schema"].schema) == ["ics_file"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"ics_file": file_id})
    await hass.async_block_till_done()

    assert (result["type"], result["reason"]) == ("abort", "reconfigure_successful")
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert entry.data["enable_calendar"] is True
    assert hass.states.get("sensor.bioabfall").state == "Morgen"
    assert "update listener" not in caplog.text


@pytest.mark.freeze_time("2026-12-25 12:00:00+00:00")
async def test_reimport_in_december_keeps_remaining_collections(hass, hass_client) -> None:
    entry = await add_entry(hass, make_ics(("Biotonne", 1), ("Papiertonne", 4)))
    file_id = await upload(hass, hass_client, make_ics(("Biotonne", 11), ("Papiertonne", 18)))
    result = await open_step(hass, "file", entry)
    await hass.config_entries.flow.async_configure(result["flow_id"], {"ics_file": file_id})
    await hass.async_block_till_done()

    assert hass.states.get("sensor.bioabfall").state == "Morgen"
    assert hass.states.get("sensor.papier").state == "29.12.2026"
    assert len(hass.data[DOMAIN][entry.entry_id].data.events) == 4


async def test_home_assistant_loads_dialog_texts(hass) -> None:
    from homeassistant.helpers.translation import async_get_translations

    texts = await async_get_translations(hass, "de", "config", [DOMAIN], config_flow=True)
    prefix = f"component.{DOMAIN}.config"
    assert texts[f"{prefix}.step.user.menu_options.file"] == "ICS-Datei importieren"
    assert texts[f"{prefix}.step.file.data.ics_file"] == "ICS-Datei"


async def test_reimport_recovers_failed_url_entry(hass, hass_client, aioclient_mock) -> None:
    aioclient_mock.get(URL, status=500)
    entry = MockConfigEntry(domain=DOMAIN, unique_id=URL, data={"ics_url": URL})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)

    file_id = await upload(hass, hass_client, make_ics(("Biotonne", 1)))
    result = await open_step(hass, "file", entry)
    await hass.config_entries.flow.async_configure(result["flow_id"], {"ics_file": file_id})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.bioabfall").state == "Morgen"


async def test_options(hass, aioclient_mock) -> None:
    aioclient_mock.get(URL, text=make_ics(("Biotonne", 1)))
    file_entry = await add_entry(hass, make_ics(("Biotonne", 1)))
    result = await hass.config_entries.options.async_init(file_entry.entry_id)
    assert list(result["data_schema"].schema) == ["enable_calendar"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"enable_calendar": False}
    )
    await hass.async_block_till_done()
    assert file_entry.options == {"enable_calendar": False}
    assert hass.states.get("calendar.abfalltermine").state == "unavailable"

    url_entry = await add_entry(hass, URL)
    result = await hass.config_entries.options.async_init(url_entry.entry_id)
    assert list(result["data_schema"].schema) == ["scan_interval_hours", "enable_calendar"]


def calendar_issue(hass, entry):
    from homeassistant.helpers import issue_registry as ir

    return ir.async_get(hass).async_get_issue(DOMAIN, f"calendar_ending_{entry.entry_id}")


async def test_yearly_update_from_repairs_dialog(hass, hass_client) -> None:
    assert await async_setup_component(hass, "repairs", {})
    entry = await add_entry(hass, make_ics(("Biotonne", 0), ("Papiertonne", 13)))
    issue = calendar_issue(hass, entry)
    assert issue is not None and issue.is_fixable

    bad_id = await upload(hass, hass_client, make_ics(("Biotonne", -1)))
    good_id = await upload(hass, hass_client, make_ics(("Biotonne", 1), ("Papiertonne", 200)))
    client = await hass_client()

    async def post(path: str, data: dict) -> dict:
        response = await client.post(f"/api/repairs/issues/fix{path}", json=data)
        assert response.status == 200, await response.text()
        return await response.json()

    result = await post("", {"handler": DOMAIN, "issue_id": issue.issue_id})
    assert (result["type"], result["step_id"]) == ("form", "file")
    last_date = dt_util.now().date() + timedelta(days=13)
    assert result["description_placeholders"]["last_date"] == f"{last_date:%d.%m.%Y}"
    path = f"/{result['flow_id']}"
    result = await post(path, {"ics_file": bad_id})
    assert result["errors"] == {"base": "only_past_collections"}
    result = await post(path, {"ics_file": good_id})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()

    assert calendar_issue(hass, entry) is None
    assert hass.states.get("sensor.bioabfall").state == "Morgen"


async def test_issue_appears_at_midnight_and_is_removed_with_entry(hass, freezer) -> None:
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    freezer.move_to("2026-12-10 12:00:00+00:00")
    entry = await add_entry(hass, make_ics(("Biotonne", 14)))
    assert calendar_issue(hass, entry) is None

    midnight = dt_util.start_of_local_day() + timedelta(days=1, seconds=1)
    freezer.move_to(midnight)
    async_fire_time_changed(hass, midnight)
    await hass.async_block_till_done()
    assert calendar_issue(hass, entry) is not None

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert calendar_issue(hass, entry) is None


async def test_url_is_only_reported_when_empty(hass, aioclient_mock) -> None:
    aioclient_mock.get(URL, text=make_ics(("Biotonne", 1)))
    entry = await add_entry(hass, URL)
    assert calendar_issue(hass, entry) is None

    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, text=make_ics(("Biotonne", -1)))
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()
    assert calendar_issue(hass, entry) is not None


async def test_next_collection_sensor(hass) -> None:
    await add_entry(
        hass, make_ics(("Restabfall", 0), ("Papiertonne", 1), ("Biotonne", 1), ("Gelber Sack", 9))
    )
    state = hass.states.get("sensor.naechste_abholung")
    assert state.state == "Heute"
    assert state.attributes["waste_type"] == "Restmuell"
    assert state.attributes["is_today"] and state.attributes["is_tomorrow"]
    assert state.attributes["today"] == ["Restmuell"]
    assert state.attributes["tomorrow"] == ["Bioabfall", "Papier"]
    last_date = dt_util.now().date() + timedelta(days=9)
    assert state.attributes["calendar_end"] == last_date.isoformat()


def test_translations_have_the_same_keys() -> None:
    def keys(value, prefix=""):
        if not isinstance(value, dict):
            return {prefix}
        return {key for name, item in value.items() for key in keys(item, f"{prefix}/{name}")}

    german, english = (
        keys(json.loads((TRANSLATIONS / f"{language}.json").read_text("utf-8")))
        for language in ("de", "en")
    )
    assert german == english
