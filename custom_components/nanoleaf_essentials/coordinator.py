"""Data update coordinator for Nanoleaf Essentials."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    CannotConnect,
    DeviceInfo,
    InvalidAuth,
    LightState,
    NanoleafEssentialsClient,
    NanoleafError,
)
from .const import DOMAIN, EFFECTS_REFRESH_INTERVAL, SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)

type NanoleafEssentialsConfigEntry = ConfigEntry[NanoleafEssentialsCoordinator]


@dataclass
class NanoleafEssentialsData:
    """Snapshot of the device state."""

    state: LightState
    effect: str | None
    effects: list[str]


class NanoleafEssentialsCoordinator(DataUpdateCoordinator[NanoleafEssentialsData]):
    """Poll the device for its state."""

    config_entry: NanoleafEssentialsConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: NanoleafEssentialsConfigEntry,
        client: NanoleafEssentialsClient,
        info: DeviceInfo,
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {info.serial}",
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        self.info = info
        self._effects: list[str] = []
        self._effects_fetched: datetime | None = None

    async def _async_update_data(self) -> NanoleafEssentialsData:
        try:
            state = await self.client.get_state()
            effect = await self.client.get_current_effect()
            now = dt_util.utcnow()
            if (
                not self._effects
                or self._effects_fetched is None
                or now - self._effects_fetched > EFFECTS_REFRESH_INTERVAL
            ):
                self._effects = await self.client.get_effects()
                self._effects_fetched = now
        except InvalidAuth as err:
            raise ConfigEntryAuthFailed("Token rejected by the device") from err
        except CannotConnect as err:
            raise UpdateFailed(f"Cannot reach the device: {err}") from err
        except NanoleafError as err:
            raise UpdateFailed(f"Error talking to the device: {err}") from err

        return NanoleafEssentialsData(
            state=state, effect=effect, effects=list(self._effects)
        )
