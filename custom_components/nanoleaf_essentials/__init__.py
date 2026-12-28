"""Nanoleaf Essentials (Matter Wi-Fi Open API) integration."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import CannotConnect, InvalidAuth, NanoleafEssentialsClient, NanoleafError
from .const import CONF_TOKEN
from .coordinator import NanoleafEssentialsConfigEntry, NanoleafEssentialsCoordinator

PLATFORMS: list[Platform] = [Platform.LIGHT]


async def async_setup_entry(
    hass: HomeAssistant, entry: NanoleafEssentialsConfigEntry
) -> bool:
    """Set up a device from a config entry."""
    client = NanoleafEssentialsClient(
        async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_TOKEN]
    )
    try:
        info = await client.get_info()
    except InvalidAuth as err:
        raise ConfigEntryAuthFailed("Token rejected by the device") from err
    except (CannotConnect, NanoleafError) as err:
        raise ConfigEntryNotReady(f"Cannot reach {entry.data[CONF_HOST]}: {err}") from err

    coordinator = NanoleafEssentialsCoordinator(hass, entry, client, info)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: NanoleafEssentialsConfigEntry
) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
