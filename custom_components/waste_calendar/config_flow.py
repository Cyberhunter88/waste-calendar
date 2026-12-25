"""Config flow for the waste calendar integration."""

from __future__ import annotations

from typing import Any

from aiohttp import ClientError
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_ENABLE_CALENDAR,
    CONF_ICS_FILE,
    CONF_ICS_URL,
    CONF_SCAN_INTERVAL_HOURS,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DOMAIN,
    MIN_SCAN_INTERVAL_HOURS,
)
from .importer import (
    FILE_SCHEMA,
    SourceError,
    async_import_upload,
    async_replace_source,
    validate_ics,
)
from .url import is_inline_ics, normalize_ics_source, source_unique_id

URL_SCHEMA = {
    vol.Required(CONF_ICS_URL): selector.TextSelector(
        selector.TextSelectorConfig(multiline=True)
    ),
}
NAME_SCHEMA = {vol.Optional(CONF_NAME, default=DEFAULT_NAME): str}


def _scan_interval_schema(default: int = DEFAULT_SCAN_INTERVAL_HOURS) -> dict[Any, Any]:
    return {
        vol.Optional(CONF_SCAN_INTERVAL_HOURS, default=default): vol.All(
            vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL_HOURS)
        ),
    }


def _calendar_schema(default: bool = True) -> dict[Any, Any]:
    return {
        vol.Optional(CONF_ENABLE_CALENDAR, default=default): selector.BooleanSelector(),
    }


async def _async_fetch_ics(hass: HomeAssistant, url: str) -> str:
    """Download an ICS feed."""

    session = async_get_clientsession(hass)
    try:
        async with session.get(url, timeout=30) as response:
            if response.status >= 400:
                raise SourceError("cannot_connect")
            return await response.text()
    except (TimeoutError, ClientError, ValueError) as err:
        raise SourceError("cannot_connect") from err


class WasteCalendarConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for waste calendar."""

    VERSION = 1

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Let the user choose between a file and a URL."""

        return self.async_show_menu(step_id="user", menu_options=["file", "url"])

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Replace the calendar of an existing entry."""

        return self.async_show_menu(step_id="reconfigure", menu_options=["file", "url"])

    async def async_step_file(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Import an uploaded ICS file."""

        errors: dict[str, str] = {}
        if user_input is not None:
            file_id = user_input.pop(CONF_ICS_FILE)
            try:
                source = await async_import_upload(self.hass, file_id)
            except SourceError as err:
                errors["base"] = err.key
            else:
                return await self._async_save(source, user_input)

        schema = dict(FILE_SCHEMA)
        if self._reconfigure_entry is None:
            schema |= NAME_SCHEMA | _calendar_schema()
        return self._show_source_form("file", schema, user_input, errors)

    async def async_step_url(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Use an ICS URL or pasted ICS content."""

        errors: dict[str, str] = {}
        if user_input is not None:
            source = normalize_ics_source(user_input[CONF_ICS_URL])
            inline = is_inline_ics(source)
            try:
                ics_text = source if inline else await _async_fetch_ics(self.hass, source)
                validate_ics(ics_text, require_upcoming=inline)
            except SourceError as err:
                errors["base"] = err.key
            else:
                return await self._async_save(source, user_input)

        schema = dict(URL_SCHEMA)
        if self._reconfigure_entry is None:
            schema |= NAME_SCHEMA | _scan_interval_schema() | _calendar_schema()
        return self._show_source_form("url", schema, user_input, errors)

    @property
    def _reconfigure_entry(self) -> config_entries.ConfigEntry | None:
        """Return the entry being reconfigured, if any."""

        if self.context.get("source") != config_entries.SOURCE_RECONFIGURE:
            return None
        return self.hass.config_entries.async_get_entry(self.context["entry_id"])

    def _show_source_form(
        self,
        step_id: str,
        schema: dict[Any, Any],
        user_input: dict[str, Any] | None,
        errors: dict[str, str],
    ) -> config_entries.ConfigFlowResult:
        """Show a source form and keep previous input after an error."""

        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), user_input),
            errors=errors,
        )

    async def _async_save(
        self, source: str, user_input: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Create a new entry or replace the calendar of the existing one."""

        entry = self._reconfigure_entry
        if entry is None:
            await self.async_set_unique_id(source_unique_id(source))
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=user_input[CONF_NAME],
                data={**user_input, CONF_ICS_URL: source},
            )

        if not async_replace_source(self.hass, entry, source):
            return self.async_abort(reason="already_configured")
        return self.async_abort(reason="reconfigure_successful")

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Create the options flow."""

        return WasteCalendarOptionsFlow(config_entry)


class WasteCalendarOptionsFlow(config_entries.OptionsFlow):
    """Handle options for the integration."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        """Initialize options flow."""

        self._config_entry = config_entry

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Manage options."""

        if user_input is not None:
            return self.async_create_entry(
                title="", data={**self._config_entry.options, **user_input}
            )

        current = {**self._config_entry.data, **self._config_entry.options}
        schema = _calendar_schema(current.get(CONF_ENABLE_CALENDAR, False))
        if not is_inline_ics(current[CONF_ICS_URL]):
            schema = (
                _scan_interval_schema(
                    current.get(CONF_SCAN_INTERVAL_HOURS, DEFAULT_SCAN_INTERVAL_HOURS)
                )
                | schema
            )
        return self.async_show_form(step_id="init", data_schema=vol.Schema(schema))
