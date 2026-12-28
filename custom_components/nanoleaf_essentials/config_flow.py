"""Config flow for Nanoleaf Essentials (Matter Wi-Fi Open API)."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_REAUTH, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    CannotConnect,
    NanoleafEssentialsClient,
    NanoleafError,
    PairingNotAllowed,
)
from .const import CONF_TOKEN, DOMAIN, PAIRING_INTERVAL, PAIRING_TIMEOUT

_LOGGER = logging.getLogger(__name__)


class NanoleafEssentialsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow: enter host, then pair via "Connect to API"."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise the flow."""
        self._host: str | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the device address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            client = NanoleafEssentialsClient(async_get_clientsession(self.hass), host)
            try:
                await client.probe()
            except CannotConnect:
                errors["base"] = "cannot_connect"
            else:
                self._host = host
                return await self.async_step_pair()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_HOST): str}),
            errors=errors,
        )

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Request a token while the pairing window is open."""
        assert self._host is not None
        errors: dict[str, str] = {}

        if user_input is not None:
            client = NanoleafEssentialsClient(
                async_get_clientsession(self.hass), self._host
            )
            try:
                token = await client.request_token_when_ready(
                    PAIRING_TIMEOUT, PAIRING_INTERVAL
                )
                client.token = token
                info = await client.get_info()
            except PairingNotAllowed:
                errors["base"] = "pairing_not_allowed"
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except NanoleafError:
                _LOGGER.exception("Unexpected error while pairing")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(info.serial)
                if self.source == SOURCE_REAUTH:
                    self._abort_if_unique_id_mismatch(reason="wrong_device")
                    return self.async_update_reload_and_abort(
                        self._get_reauth_entry(),
                        data_updates={CONF_HOST: self._host, CONF_TOKEN: token},
                    )
                self._abort_if_unique_id_configured(updates={CONF_HOST: self._host})
                return self.async_create_entry(
                    title=info.name,
                    data={CONF_HOST: self._host, CONF_TOKEN: token},
                )

        return self.async_show_form(
            step_id="pair",
            description_placeholders={"host": self._host},
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start re-authentication when the token stops working."""
        self._host = entry_data[CONF_HOST]
        return await self.async_step_pair()
