"""Config flow for Diyanet Awqat Salah."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    AwqatSalahAuthError,
    AwqatSalahClient,
    AwqatSalahConnectionError,
    AwqatSalahError,
    AwqatSalahQuotaError,
    Place,
)
from .const import (
    CONF_CITY_ID,
    CONF_CITY_NAME,
    CONF_COUNTRY_ID,
    CONF_NOTIFY_AT_TIME,
    CONF_NOTIFY_ENTITIES,
    CONF_NOTIFY_PRAYERS,
    CONF_NOTIFY_SERVICES,
    CONF_REMINDER_MINUTES,
    CONF_STATE_ID,
    DEFAULT_NOTIFY_AT_TIME,
    DEFAULT_NOTIFY_PRAYERS,
    DEFAULT_REMINDER_MINUTES,
    DOMAIN,
    PRAYERS,
)

_LOGGER = logging.getLogger(__name__)

CREDENTIALS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): TextSelector(
            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
        ),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.PASSWORD, autocomplete="current-password"
            )
        ),
    }
)


def _error_key(err: AwqatSalahError) -> str:
    if isinstance(err, AwqatSalahAuthError):
        return "invalid_auth"
    if isinstance(err, AwqatSalahQuotaError):
        return "quota_exceeded"
    if isinstance(err, AwqatSalahConnectionError):
        return "cannot_connect"
    _LOGGER.warning("Awqat Salah API error: %s", err)
    return "api_error"


def _place_schema(key: str, places: list[Place], default: str | None = None) -> vol.Schema:
    options = [
        SelectOptionDict(value=str(place.id), label=place.name)
        for place in sorted(places, key=lambda place: place.name)
    ]
    marker = vol.Required(key, default=default) if default else vol.Required(key)
    return vol.Schema(
        {
            marker: SelectSelector(
                SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN)
            )
        }
    )


def _name_of(places: list[Place], place_id: int) -> str:
    return next((place.name for place in places if place.id == place_id), str(place_id))


class AwqatSalahConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the setup: credentials, then country, state and city."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._client: AwqatSalahClient | None = None
        self._credentials: dict[str, str] = {}
        self._countries: list[Place] = []
        self._states: list[Place] = []
        self._cities: list[Place] = []
        self._country_id: int | None = None
        self._state_id: int | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> AwqatSalahOptionsFlow:
        """Return the options flow."""
        return AwqatSalahOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the Awqat Salah account."""
        errors: dict[str, str] = {}
        if user_input is not None:
            client = AwqatSalahClient(
                async_get_clientsession(self.hass),
                user_input[CONF_EMAIL].strip(),
                user_input[CONF_PASSWORD],
            )
            try:
                await client.async_login()
                self._countries = await client.async_get_countries()
            except AwqatSalahError as err:
                errors["base"] = _error_key(err)
            else:
                if not self._countries:
                    errors["base"] = "api_error"
                else:
                    self._client = client
                    self._credentials = {
                        CONF_EMAIL: user_input[CONF_EMAIL].strip(),
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    }
                    return await self.async_step_country()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA, user_input
            ),
            errors=errors,
        )

    async def async_step_country(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the country."""
        assert self._client is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            country_id = int(user_input[CONF_COUNTRY_ID])
            try:
                self._states = await self._client.async_get_states(country_id)
            except AwqatSalahError as err:
                errors["base"] = _error_key(err)
            else:
                if not self._states:
                    errors["base"] = "api_error"
                else:
                    self._country_id = country_id
                    return await self.async_step_state()
        default = next(
            (
                str(place.id)
                for place in self._countries
                if (place.code or "").upper() in ("TURKIYE", "TURKEY", "TR")
                or place.name.upper().replace("İ", "I") in ("TÜRKIYE", "TURKIYE")
            ),
            None,
        )
        return self.async_show_form(
            step_id="country",
            data_schema=_place_schema(CONF_COUNTRY_ID, self._countries, default),
            errors=errors,
        )

    async def async_step_state(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the state (province)."""
        assert self._client is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            state_id = int(user_input[CONF_STATE_ID])
            try:
                self._cities = await self._client.async_get_cities(state_id)
            except AwqatSalahError as err:
                errors["base"] = _error_key(err)
            else:
                if not self._cities:
                    errors["base"] = "api_error"
                else:
                    self._state_id = state_id
                    return await self.async_step_city()
        return self.async_show_form(
            step_id="state",
            data_schema=_place_schema(CONF_STATE_ID, self._states),
            errors=errors,
        )

    async def async_step_city(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the city (district)."""
        if user_input is not None:
            city_id = int(user_input[CONF_CITY_ID])
            await self.async_set_unique_id(str(city_id))
            self._abort_if_unique_id_configured()
            city = _name_of(self._cities, city_id)
            state = _name_of(self._states, self._state_id or 0)
            title = city if city.casefold() == state.casefold() else f"{city} ({state})"
            return self.async_create_entry(
                title=title,
                data={
                    **self._credentials,
                    CONF_COUNTRY_ID: self._country_id,
                    CONF_STATE_ID: self._state_id,
                    CONF_CITY_ID: city_id,
                    CONF_CITY_NAME: city,
                },
            )
        return self.async_show_form(
            step_id="city", data_schema=_place_schema(CONF_CITY_ID, self._cities)
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start re-authentication."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the credentials again."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            client = AwqatSalahClient(
                async_get_clientsession(self.hass),
                user_input[CONF_EMAIL].strip(),
                user_input[CONF_PASSWORD],
            )
            try:
                await client.async_login()
            except AwqatSalahError as err:
                errors["base"] = _error_key(err)
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_EMAIL: user_input[CONF_EMAIL].strip(),
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA,
                user_input or {CONF_EMAIL: entry.data.get(CONF_EMAIL)},
            ),
            errors=errors,
        )


class AwqatSalahOptionsFlow(OptionsFlow):
    """Notification settings."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the notification options."""
        if user_input is not None:
            user_input[CONF_REMINDER_MINUTES] = int(user_input[CONF_REMINDER_MINUTES])
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        services = sorted(
            f"notify.{name}"
            for name in self.hass.services.async_services().get("notify", {})
            if name != "send_message"
        )
        # Keep already selected services visible even if they are gone for now.
        for service in options.get(CONF_NOTIFY_SERVICES, []):
            if service not in services:
                services.append(service)

        schema = vol.Schema(
            {
                vol.Optional(CONF_NOTIFY_SERVICES, default=[]): SelectSelector(
                    SelectSelectorConfig(
                        options=services,
                        multiple=True,
                        custom_value=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(CONF_NOTIFY_ENTITIES, default=[]): EntitySelector(
                    EntitySelectorConfig(domain="notify", multiple=True)
                ),
                vol.Optional(
                    CONF_NOTIFY_PRAYERS, default=DEFAULT_NOTIFY_PRAYERS
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=list(PRAYERS),
                        multiple=True,
                        translation_key="prayer",
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                vol.Optional(
                    CONF_NOTIFY_AT_TIME, default=DEFAULT_NOTIFY_AT_TIME
                ): BooleanSelector(),
                vol.Optional(
                    CONF_REMINDER_MINUTES, default=DEFAULT_REMINDER_MINUTES
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0,
                        max=120,
                        step=1,
                        unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, options),
        )
