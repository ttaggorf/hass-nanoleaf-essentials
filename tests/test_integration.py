"""Config flow and full-setup tests through a real Home Assistant core."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nanoleaf_essentials import api, config_flow
from custom_components.nanoleaf_essentials.const import CONF_TOKEN, DOMAIN
from mock_device import INFO, TOKEN

ENTITY_ID = "light.nanoleaf_rope_light"


@pytest.fixture(autouse=True)
def _enable(enable_custom_integrations, socket_enabled):
    """Allow custom integrations and localhost sockets in every test here."""


@pytest.fixture
def point_client_at_mock(monkeypatch, device):
    """Make the integration talk to the mock server's port."""
    _, host, port = device
    monkeypatch.setattr(api, "DEFAULT_PORT", port)
    return host


@pytest.fixture
def fast_pairing(monkeypatch):
    """Shrink the 30 s pairing wait so tests stay quick."""
    monkeypatch.setattr(config_flow, "PAIRING_TIMEOUT", 0.3)
    monkeypatch.setattr(config_flow, "PAIRING_INTERVAL", 0.05)


async def test_config_flow_pairing_then_create_entry(
    hass: HomeAssistant, device, point_client_at_mock, fast_pairing
):
    mock, _, _ = device
    host = point_client_at_mock

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "pair"

    # Submit while the pairing window never opens -> friendly error, stay on step.
    mock.pairing_open = False
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "pairing_not_allowed"}

    # Open the window (user taps "Connect to API") and submit again.
    mock.pairing_open = True
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == INFO["name"]
    assert result["data"] == {CONF_HOST: host, CONF_TOKEN: TOKEN}
    assert result["result"].unique_id == INFO["serialNo"]


async def test_config_flow_cannot_connect(hass: HomeAssistant, monkeypatch):
    monkeypatch.setattr(api, "DEFAULT_PORT", 1)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_config_flow_aborts_if_already_configured(
    hass: HomeAssistant, device, point_client_at_mock
):
    mock, _, _ = device
    host = point_client_at_mock
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=INFO["serialNo"],
        data={CONF_HOST: host, CONF_TOKEN: TOKEN},
    ).add_to_hass(hass)
    mock.pairing_open = True

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def setup_entry(hass, host, token=TOKEN) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=INFO["serialNo"],
        data={CONF_HOST: host, CONF_TOKEN: token},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_setup_creates_light_with_effects(
    hass: HomeAssistant, device, point_client_at_mock
):
    entry = await setup_entry(hass, point_client_at_mock)
    assert entry.state is ConfigEntryState.LOADED

    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == "on"
    assert "Vapor Wave" in state.attributes["effect_list"]
    assert state.attributes["brightness"] == round(51 * 255 / 100)

    # Entry unloads cleanly.
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_service_call_effect_and_brightness(
    hass: HomeAssistant, device, point_client_at_mock
):
    """The exact call the Day/Night scenes will make."""
    mock, _, _ = device
    await setup_entry(hass, point_client_at_mock)

    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": ENTITY_ID, "effect": "Vapor Wave", "brightness_pct": 20},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert mock.effect == "Vapor Wave"
    assert mock.brightness == 20

    await hass.services.async_call(
        "light", "turn_off", {"entity_id": ENTITY_ID}, blocking=True
    )
    assert mock.on is False


async def test_yellow_status_colour_like_the_door_automation(
    hass: HomeAssistant, device, point_client_at_mock
):
    mock, _, _ = device
    await setup_entry(hass, point_client_at_mock)
    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": ENTITY_ID, "rgb_color": [255, 255, 0], "brightness": 255},
        blocking=True,
    )
    assert (mock.hue, mock.sat, mock.brightness) == (60, 100, 100)
    assert mock.effect is None


async def test_bad_token_triggers_reauth(
    hass: HomeAssistant, device, point_client_at_mock
):
    entry = await setup_entry(hass, point_client_at_mock, token="wrong")
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert any(f["context"]["source"] == config_entries.SOURCE_REAUTH for f in flows)


async def test_unreachable_device_retries(hass: HomeAssistant, monkeypatch):
    monkeypatch.setattr(api, "DEFAULT_PORT", 1)
    entry = await setup_entry(hass, "127.0.0.1")
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_config_flow_waits_for_connect_to_api(
    hass: HomeAssistant, device, point_client_at_mock, monkeypatch
):
    """Press Submit first; the user taps Connect to API during the wait."""
    mock, _, _ = device
    host = point_client_at_mock
    monkeypatch.setattr(config_flow, "PAIRING_TIMEOUT", 5)
    monkeypatch.setattr(config_flow, "PAIRING_INTERVAL", 0.05)
    mock.pairing_open = False

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host}
    )

    async def user_taps_connect_to_api():
        await asyncio.sleep(0.5)
        mock.pairing_open = True

    tap = asyncio.create_task(user_taps_connect_to_api())
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await tap
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TOKEN] == TOKEN


async def test_config_flow_manual_token(
    hass: HomeAssistant, device, point_client_at_mock
):
    """A pasted token skips pairing entirely (window is closed throughout)."""
    mock, _, _ = device
    host = point_client_at_mock
    mock.pairing_open = False

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host, CONF_TOKEN: f"  {TOKEN}  "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_HOST: host, CONF_TOKEN: TOKEN}
    assert result["title"] == INFO["name"]
    assert not [r for r in mock.requests if r[1] == "/new"]


async def test_config_flow_manual_token_invalid(
    hass: HomeAssistant, device, point_client_at_mock
):
    host = point_client_at_mock
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host, CONF_TOKEN: "not-a-real-token"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "invalid_auth"}

    # Fix the token on the same form and it goes through.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host, CONF_TOKEN: TOKEN}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_config_flow_manual_token_unreachable(hass: HomeAssistant, monkeypatch):
    monkeypatch.setattr(api, "DEFAULT_PORT", 1)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_TOKEN: TOKEN}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_reauth_with_pasted_token(
    hass: HomeAssistant, device, point_client_at_mock
):
    host = point_client_at_mock
    entry = await setup_entry(hass, host, token="wrong")
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flow = next(
        f
        for f in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
        if f["context"]["source"] == config_entries.SOURCE_REAUTH
    )
    assert flow["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_TOKEN: "still-wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_TOKEN: TOKEN}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data[CONF_TOKEN] == TOKEN
    assert entry.state is ConfigEntryState.LOADED


async def test_reauth_blank_token_falls_back_to_pairing(
    hass: HomeAssistant, device, point_client_at_mock, fast_pairing
):
    mock, _, _ = device
    host = point_client_at_mock
    entry = await setup_entry(hass, host, token="wrong")
    mock.pairing_open = True
    flow = next(
        f
        for f in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
        if f["context"]["source"] == config_entries.SOURCE_REAUTH
    )
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert result["step_id"] == "pair"
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data[CONF_TOKEN] == TOKEN
