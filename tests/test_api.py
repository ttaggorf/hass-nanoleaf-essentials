"""Tests for the API client against the mock device."""

from __future__ import annotations

import asyncio

import pytest

from custom_components.nanoleaf_essentials.api import (
    ApiError,
    CannotConnect,
    InvalidAuth,
    NanoleafEssentialsClient,
    PairingNotAllowed,
)
from mock_device import EFFECTS, INFO, TOKEN


def make_client(session, host, port, token=TOKEN):
    return NanoleafEssentialsClient(session, host, token, port=port)


async def test_probe_ok_on_404_root(device, session):
    _, host, port = device
    await make_client(session, host, port, None).probe()


async def test_probe_unreachable(session):
    # Port 1 on localhost: nothing listens there.
    with pytest.raises(CannotConnect):
        await NanoleafEssentialsClient(session, "127.0.0.1", None, port=1).probe()


async def test_token_refused_while_window_closed(device, session):
    mock, host, port = device
    mock.pairing_open = False
    with pytest.raises(PairingNotAllowed):
        await make_client(session, host, port, None).request_token()


async def test_token_granted_while_window_open(device, session):
    mock, host, port = device
    mock.pairing_open = True
    assert await make_client(session, host, port, None).request_token() == TOKEN


async def test_token_falls_back_to_get_on_405(device, session):
    mock, host, port = device
    mock.pairing_open = True
    mock.new_methods_allowed = {"GET"}
    assert await make_client(session, host, port, None).request_token() == TOKEN
    assert [m for m, p, _ in mock.requests if p == "/new"] == ["POST", "GET"]


async def test_info(device, session):
    _, host, port = device
    info = await make_client(session, host, port).get_info()
    assert info.serial == INFO["serialNo"]
    assert info.model == "NL72K6"
    assert info.firmware == "3.0.26"


async def test_state_parsing(device, session):
    mock, host, port = device
    state = await make_client(session, host, port).get_state()
    assert state.on is True
    assert state.brightness_pct == 51
    assert (state.min_kelvin, state.max_kelvin) == (2127, 6535)
    assert state.color_mode == "ct"
    mock.effect = "Vapor Wave"
    assert (await make_client(session, host, port).get_state()).color_mode == "effect"


async def test_effects_list(device, session):
    _, host, port = device
    assert await make_client(session, host, port).get_effects() == EFFECTS
    assert "Vapor Wave" in EFFECTS


@pytest.mark.parametrize("style", ["json_string", "bare"])
async def test_current_effect_both_body_styles(device, session, style):
    mock, host, port = device
    mock.effect_body_style = style
    client = make_client(session, host, port)
    assert await client.get_current_effect() is None  # "*Solid*" -> None
    mock.effect = "Vapor Wave"
    assert await client.get_current_effect() == "Vapor Wave"


async def test_select_effect_and_unknown_effect(device, session):
    mock, host, port = device
    client = make_client(session, host, port)
    await client.select_effect("Vapor Wave")
    assert mock.effect == "Vapor Wave"
    with pytest.raises(ApiError) as err:
        await client.select_effect("Nope")
    assert err.value.status == 422


async def test_state_writes(device, session):
    mock, host, port = device
    client = make_client(session, host, port)
    await client.set_on(False)
    assert mock.on is False
    await client.set_brightness(20)
    assert mock.brightness == 20
    await client.set_hs(321, 56)
    assert (mock.hue, mock.sat, mock.color_mode) == (321, 56, "hs")
    await client.set_color_temp(3000)
    assert (mock.ct, mock.color_mode) == (3000, "ct")


async def test_brightness_clamped_and_duration(device, session):
    mock, host, port = device
    client = make_client(session, host, port)
    await client.set_brightness(250, duration=2.4)
    assert mock.brightness == 100
    body = [b for m, p, b in mock.requests if m == "PUT" and p == "/state"][-1]
    assert body == {"brightness": {"value": 100, "duration": 2}}


async def test_bad_token(device, session):
    _, host, port = device
    with pytest.raises(InvalidAuth):
        await make_client(session, host, port, "wrong").get_state()
    with pytest.raises(InvalidAuth):
        await make_client(session, host, port, None).get_state()


async def test_token_waits_for_window_to_open(device, session):
    """Press Submit first, tap Connect to API a moment later."""
    mock, host, port = device
    mock.pairing_open = False

    async def open_window_later():
        await asyncio.sleep(0.4)
        mock.pairing_open = True

    task = asyncio.create_task(open_window_later())
    client = make_client(session, host, port, None)
    token = await client.request_token_when_ready(timeout=3, interval=0.1)
    await task
    assert token == TOKEN
    # It really did retry while the window was closed.
    assert len([r for r in mock.requests if r[1] == "/new"]) > 1


async def test_token_wait_gives_up_after_timeout(device, session):
    mock, host, port = device
    mock.pairing_open = False
    with pytest.raises(PairingNotAllowed):
        await make_client(session, host, port, None).request_token_when_ready(
            timeout=0.3, interval=0.1
        )


async def _raw_server(handler):
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


# Exactly what the light sends for a PUT (captured from a real device).
REAL_DEVICE_204 = (
    b"HTTP/1.1 204 No Content\r\n"
    b"Content-Type: application/json\r\n"
    b"Transfer-Encoding: chunked\r\n\r\n"
    b"0\r\n\r\n"
)


async def test_put_survives_real_device_chunked_204(session):
    """aiohttp rejects this reply with 'Bad status line' (b'0'); we must not."""
    seen: list[bytes] = []

    async def handle(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        length = int(head.lower().split(b"content-length: ")[1].split(b"\r\n")[0])
        body = await reader.readexactly(length)
        seen.append(head + body)
        writer.write(REAL_DEVICE_204)
        await writer.drain()
        writer.close()

    server, port = await _raw_server(handle)
    try:
        client = make_client(session, "127.0.0.1", port, "tok")
        await client.set_on(True)
        await client.select_effect("Vapor Wave")
        await client.set_brightness(20)
    finally:
        server.close()
        await server.wait_closed()
    assert len(seen) == 3
    assert seen[0].startswith(b"PUT /api/v1/tok/state HTTP/1.1")
    assert b'{"on": {"value": true}}' in seen[0]
    assert seen[1].startswith(b"PUT /api/v1/tok/effects HTTP/1.1")
    assert b'{"select": "Vapor Wave"}' in seen[1]
    assert all(b"connection: close" in m.lower() for m in seen)


async def test_put_reports_error_status(session):
    async def handle(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 4\r\n\r\nnope")
        await writer.drain()
        writer.close()

    server, port = await _raw_server(handle)
    try:
        with pytest.raises(InvalidAuth):
            await make_client(session, "127.0.0.1", port, "bad").set_on(True)
    finally:
        server.close()
        await server.wait_closed()


async def test_put_unreachable_is_cannot_connect(session):
    with pytest.raises(CannotConnect):
        await make_client(session, "127.0.0.1", 1, "tok").set_on(True)
