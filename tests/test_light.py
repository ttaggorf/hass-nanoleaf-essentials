"""Entity-level tests: real HA classes, real client, mock device."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.components.light import ColorMode, LightEntityFeature
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.nanoleaf_essentials.api import (
    DeviceInfo,
    NanoleafEssentialsClient,
)
from custom_components.nanoleaf_essentials.coordinator import NanoleafEssentialsData
from custom_components.nanoleaf_essentials.light import NanoleafEssentialsLight
from mock_device import INFO, TOKEN


async def build(device, session):
    mock, host, port = device
    client = NanoleafEssentialsClient(session, host, TOKEN, port=port)
    coordinator = MagicMock()
    coordinator.client = client
    coordinator.info = DeviceInfo.from_api(INFO)

    async def refresh():
        coordinator.data = NanoleafEssentialsData(
            state=await client.get_state(),
            effect=await client.get_current_effect(),
            effects=await client.get_effects(),
        )

    coordinator.async_request_refresh = AsyncMock(side_effect=refresh)
    await refresh()
    return mock, NanoleafEssentialsLight(coordinator), coordinator


async def test_static_properties(device, session):
    _, light, _ = await build(device, session)
    assert light.unique_id == INFO["serialNo"]
    assert light.supported_features == (
        LightEntityFeature.EFFECT | LightEntityFeature.TRANSITION
    )
    assert light.supported_color_modes == {ColorMode.COLOR_TEMP, ColorMode.HS}
    assert "Vapor Wave" in light.effect_list
    assert light.device_info["model"] == "NL72K6"


async def test_state_mapping(device, session):
    mock, light, coord = await build(device, session)
    assert light.is_on
    assert light.brightness == round(51 * 255 / 100)
    assert light.color_mode == ColorMode.COLOR_TEMP
    assert light.color_temp_kelvin == 3597
    assert (light.min_color_temp_kelvin, light.max_color_temp_kelvin) == (2127, 6535)
    assert light.effect is None
    mock.effect = "Vapor Wave"
    await coord.async_request_refresh()
    assert light.effect == "Vapor Wave"
    assert light.color_mode == ColorMode.HS


async def test_turn_on_effect_and_brightness_sequence(device, session):
    """The Day/Night use case: Vapor Wave at 20 % brightness."""
    mock, light, _ = await build(device, session)
    mock.on = False
    mock.requests.clear()
    await light.async_turn_on(effect="Vapor Wave", brightness=51)  # 20 %
    writes = [(p, b) for m, p, b in mock.requests if m == "PUT"]
    assert writes == [
        ("/state", {"on": {"value": True}}),
        ("/effects", {"select": "Vapor Wave"}),
        ("/state", {"brightness": {"value": 20}}),
    ]
    assert mock.on and mock.effect == "Vapor Wave" and mock.brightness == 20


async def test_turn_on_full_brightness_is_100_percent(device, session):
    mock, light, _ = await build(device, session)
    await light.async_turn_on(effect="Vapor Wave", brightness=255)
    assert mock.brightness == 100


async def test_turn_on_hs_color_clears_effect(device, session):
    mock, light, _ = await build(device, session)
    mock.effect = "Vapor Wave"
    await light.async_turn_on(hs_color=(60.0, 100.0))  # yellow
    assert mock.effect is None
    assert (mock.hue, mock.sat) == (60, 100)


async def test_turn_on_color_temp(device, session):
    mock, light, _ = await build(device, session)
    await light.async_turn_on(color_temp_kelvin=2700)
    assert mock.ct == 2700


async def test_turn_off(device, session):
    mock, light, _ = await build(device, session)
    await light.async_turn_off()
    assert mock.on is False


async def test_unknown_effect_rejected_without_calls(device, session):
    mock, light, _ = await build(device, session)
    mock.requests.clear()
    with pytest.raises(ServiceValidationError):
        await light.async_turn_on(effect="Nope")
    assert not [r for r in mock.requests if r[0] == "PUT"]


async def test_device_error_becomes_ha_error(device, session):
    mock, light, coord = await build(device, session)
    coord.client.token = "wrong"
    with pytest.raises(HomeAssistantError):
        await light.async_turn_on()


def test_config_flow_and_setup_modules_import():
    """Catches wrong HA import names (SOURCE_REAUTH, ConfigFlowResult, ...)."""
    import custom_components.nanoleaf_essentials as integration
    from custom_components.nanoleaf_essentials import config_flow

    assert config_flow.NanoleafEssentialsConfigFlow.VERSION == 1
    assert callable(integration.async_setup_entry)
