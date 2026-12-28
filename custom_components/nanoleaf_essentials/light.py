"""Light platform for Nanoleaf Essentials (Matter Wi-Fi Open API)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_HS_COLOR,
    ATTR_TRANSITION,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import NanoleafError
from .const import DOMAIN
from .coordinator import NanoleafEssentialsConfigEntry, NanoleafEssentialsCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NanoleafEssentialsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the light from a config entry."""
    async_add_entities([NanoleafEssentialsLight(entry.runtime_data)])


class NanoleafEssentialsLight(
    CoordinatorEntity[NanoleafEssentialsCoordinator], LightEntity
):
    """A Nanoleaf Essentials light with named effects (scenes)."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_color_modes = {ColorMode.COLOR_TEMP, ColorMode.HS}
    _attr_supported_features = LightEntityFeature.EFFECT | LightEntityFeature.TRANSITION

    def __init__(self, coordinator: NanoleafEssentialsCoordinator) -> None:
        """Initialise the light."""
        super().__init__(coordinator)
        info = coordinator.info
        self._attr_unique_id = info.serial
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, info.serial)},
            manufacturer=info.manufacturer,
            model=info.model,
            name=info.name,
            serial_number=info.serial,
            sw_version=info.firmware,
            hw_version=info.hardware,
        )

    # ------------------------------------------------------------------- state

    @property
    def is_on(self) -> bool:
        """Return true if the light is on."""
        return self.coordinator.data.state.on

    @property
    def brightness(self) -> int:
        """Return brightness 0-255."""
        pct = self.coordinator.data.state.brightness_pct
        return max(1, round(pct * 255 / 100)) if self.is_on else 0

    @property
    def color_mode(self) -> ColorMode:
        """Return the current colour mode."""
        if self.coordinator.data.state.color_mode == "ct":
            return ColorMode.COLOR_TEMP
        return ColorMode.HS

    @property
    def hs_color(self) -> tuple[float, float]:
        """Return hue/saturation."""
        state = self.coordinator.data.state
        return (state.hue, state.saturation)

    @property
    def color_temp_kelvin(self) -> int:
        """Return colour temperature in Kelvin."""
        return self.coordinator.data.state.color_temp_kelvin

    @property
    def min_color_temp_kelvin(self) -> int:
        """Return the warmest supported temperature."""
        return self.coordinator.data.state.min_kelvin

    @property
    def max_color_temp_kelvin(self) -> int:
        """Return the coolest supported temperature."""
        return self.coordinator.data.state.max_kelvin

    @property
    def effect_list(self) -> list[str]:
        """Return the available effects."""
        return self.coordinator.data.effects

    @property
    def effect(self) -> str | None:
        """Return the active effect."""
        return self.coordinator.data.effect

    # ---------------------------------------------------------------- commands

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on, optionally selecting an effect, colour and brightness."""
        client = self.coordinator.client
        effect = kwargs.get(ATTR_EFFECT)
        if effect is not None and effect not in self.effect_list:
            raise ServiceValidationError(
                f"Effect '{effect}' is not available. Choose one of: "
                f"{', '.join(self.effect_list)}"
            )

        try:
            await client.set_on(True)
            # Effect first, then brightness, so brightness is not overridden by
            # the effect's own palette.
            if effect is not None:
                await client.select_effect(effect)
            elif ATTR_HS_COLOR in kwargs:
                hue, sat = kwargs[ATTR_HS_COLOR]
                await client.set_hs(hue, sat)
            elif ATTR_COLOR_TEMP_KELVIN in kwargs:
                await client.set_color_temp(kwargs[ATTR_COLOR_TEMP_KELVIN])

            if ATTR_BRIGHTNESS in kwargs:
                pct = max(1, round(kwargs[ATTR_BRIGHTNESS] * 100 / 255))
                await client.set_brightness(pct, kwargs.get(ATTR_TRANSITION))
        except NanoleafError as err:
            raise HomeAssistantError(f"Could not control {self.name}: {err}") from err

        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the light off."""
        try:
            await self.coordinator.client.set_on(False)
        except NanoleafError as err:
            raise HomeAssistantError(f"Could not control {self.name}: {err}") from err
        await self.coordinator.async_request_refresh()
