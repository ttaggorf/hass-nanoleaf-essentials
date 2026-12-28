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
    InvalidAuth,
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
            token = (user_input.get(CONF_TOKEN) or "").strip()
            self._host = host
            if token:
                # Manual token: skip the pairing window entirely.
                result, errors = await self._async_try_token(token)
                if result is not None:
                    return result
            else:
                client = NanoleafEssentialsClient(
                    async_get_clientsession(self.hass), host
                )
                try:
                    await client.probe()
                except CannotConnect:
                    errors["base"] = "cannot_connect"
                else:
                    return await self.async_step_pair()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=self._host or ""): str,
                    vol.Optional(CONF_TOKEN): str,
                }
            ),
            errors=errors,
        )

    async def _async_try_token(
        self, token: str
    ) -> tuple[ConfigFlowResult | None, dict[str, str]]:
        """Validate a token against the device; return (result, errors)."""
        assert self._host is not None
        client = NanoleafEssentialsClient(
            async_get_clientsession(self.hass), self._host, token
        )
        try:
            info = await client.get_info()
        except InvalidAuth:
            return None, {"base": "invalid_auth"}
        except CannotConnect:
            return None, {"base": "cannot_connect"}
        except NanoleafError:
            _LOGGER.exception("Unexpected error while checking token")
            return None, {"base": "unknown"}
        return await self._async_finish(info, token), {}

    async def _async_finish(self, info: Any, token: str) -> ConfigFlowResult:
        """Create the entry (or update it when re-authenticating)."""
        assert self._host is not None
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
                return await self._async_finish(info, token)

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
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Re-authenticate with a pasted token, or leave blank to pair again."""
        errors: dict[str, str] = {}
        if user_input is not None:
            token = (user_input.get(CONF_TOKEN) or "").strip()
            if not token:
                return await self.async_step_pair()
            result, errors = await self._async_try_token(token)
            if result is not None:
                return result

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Optional(CONF_TOKEN): str}),
            description_placeholders={"host": self._host},
            errors=errors,
        )
