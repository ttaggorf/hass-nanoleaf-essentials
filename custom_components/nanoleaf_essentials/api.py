"""Async client for the Nanoleaf Matter Wi-Fi Essentials local Open API.

The API is plain HTTP on port 16021 and mirrors the Light Panels API:

* ``POST /api/v1/new``                      -> ``{"auth_token": "..."}`` (only while
  the pairing window opened by "Connect to API" in the Nanoleaf app is open)
* ``GET  /api/v1/<token>/``                 -> device info
* ``GET  /api/v1/<token>/state``            -> on / brightness / hue / sat / ct / colorMode
* ``PUT  /api/v1/<token>/state``            -> 204 No Content
* ``GET  /api/v1/<token>/effects/effectsList``
* ``GET  /api/v1/<token>/effects/select``   -> current effect
* ``PUT  /api/v1/<token>/effects``          -> ``{"select": "<name>"}``, 204 No Content
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from typing import Any

import aiohttp

DEFAULT_PORT = 16021
REQUEST_TIMEOUT = 10


class NanoleafError(Exception):
    """Base error for this client."""


class CannotConnect(NanoleafError):
    """The device could not be reached."""


class InvalidAuth(NanoleafError):
    """The token was rejected (HTTP 401)."""


class PairingNotAllowed(NanoleafError):
    """The device refuses to hand out a token (pairing window closed, HTTP 403)."""


class ApiError(NanoleafError):
    """Any other unexpected HTTP error."""

    def __init__(self, status: int, message: str = "") -> None:
        """Store the HTTP status."""
        super().__init__(f"HTTP {status}: {message}" if message else f"HTTP {status}")
        self.status = status


@dataclass(frozen=True)
class DeviceInfo:
    """Static device information."""

    name: str
    serial: str
    manufacturer: str
    model: str
    firmware: str
    hardware: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> DeviceInfo:
        """Build from the root endpoint response."""
        return cls(
            name=data.get("name", "Nanoleaf"),
            serial=str(data["serialNo"]),
            manufacturer=data.get("manufacturer", "Nanoleaf"),
            model=data.get("model", ""),
            firmware=data.get("firmwareVersion", ""),
            hardware=data.get("hardwareVersion", ""),
        )


@dataclass(frozen=True)
class LightState:
    """Current light state."""

    on: bool
    brightness_pct: float
    hue: float
    saturation: float
    color_temp_kelvin: int
    min_kelvin: int
    max_kelvin: int
    color_mode: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> LightState:
        """Build from the /state response."""
        brightness = data["brightness"]
        max_brightness = brightness.get("max") or 100
        ct = data.get("ct", {})
        return cls(
            on=bool(data["on"]["value"]),
            brightness_pct=brightness["value"] * 100 / max_brightness,
            hue=data.get("hue", {}).get("value", 0),
            saturation=data.get("sat", {}).get("value", 0),
            color_temp_kelvin=ct.get("value", 4000),
            min_kelvin=ct.get("min", 2127),
            max_kelvin=ct.get("max", 6535),
            color_mode=str(data.get("colorMode", "")),
        )


class NanoleafEssentialsClient:
    """Thin async wrapper around the local Open API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        token: str | None = None,
        port: int | None = None,
    ) -> None:
        """Initialise the client."""
        self._session = session
        self.host = host
        self.token = token
        # Resolved at call time so tests can point the client at a mock server.
        self.port = port or DEFAULT_PORT

    @property
    def _root(self) -> str:
        return f"http://{self.host}:{self.port}"

    async def _request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        authenticated: bool = True,
    ) -> Any:
        """Send a request and return decoded JSON (or None for empty bodies)."""
        if authenticated:
            if not self.token:
                raise InvalidAuth("No token configured")
            url = f"{self._root}/api/v1/{self.token}{path}"
        else:
            url = f"{self._root}/api/v1{path}"

        if method == "PUT":
            status, text = await self._put(url, body)
        else:
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT):
                    async with self._session.request(
                        method, url, headers={"Connection": "close"}
                    ) as resp:
                        text = await resp.text()
                        status = resp.status
            except (aiohttp.ClientError, TimeoutError) as err:
                raise CannotConnect(str(err) or type(err).__name__) from err

        if status == 401:
            raise InvalidAuth(text)
        if status == 403:
            raise PairingNotAllowed(text)
        if status >= 400:
            raise ApiError(status, text)
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except ValueError:
            return text

    async def _put(self, url: str, body: Any) -> tuple[int, str]:
        """Send a PUT over a bare socket and return (status, text).

        The device answers PUTs with ``204 No Content`` but also sets
        ``Transfer-Encoding: chunked`` and follows it with a stray ``0\\r\\n\\r\\n``.
        aiohttp finishes the 204 and then tries to parse that ``0`` as the start of a
        new response, failing with "Bad status line". We only need the status line,
        so read just that and the headers and ignore whatever trails them.
        """
        path = url[len(self._root) :]
        payload = json.dumps(body).encode()
        request = (
            f"PUT {path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(payload)}\r\n"
            "Connection: close\r\n"
            "\r\n"
        ).encode() + payload

        writer = None
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                reader, writer = await asyncio.open_connection(self.host, self.port)
                writer.write(request)
                await writer.drain()
                head = await reader.readuntil(b"\r\n\r\n")
                status = int(head.split(b" ", 2)[1])
                text = ""
                if status >= 400:
                    # Error replies carry a short message; grab what arrives.
                    try:
                        async with asyncio.timeout(1):
                            text = (await reader.read(4096)).decode(errors="replace")
                    except TimeoutError:
                        pass
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError, IndexError) as err:
            raise CannotConnect(str(err) or type(err).__name__) from err
        finally:
            if writer is not None:
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass
        return status, text

    # ------------------------------------------------------------------ pairing

    async def probe(self) -> None:
        """Check that something answers HTTP on the Open API port."""
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                async with self._session.get(
                    f"{self._root}/", headers={"Connection": "close"}
                ) as resp:
                    await resp.read()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CannotConnect(str(err) or type(err).__name__) from err

    async def request_token(self) -> str:
        """Ask the device for a new token (pairing window must be open)."""
        try:
            data = await self._request("POST", "/new", authenticated=False)
        except ApiError as err:
            if err.status != 405:
                raise
            # Some firmware variants only accept GET on /new.
            data = await self._request("GET", "/new", authenticated=False)
        if not isinstance(data, dict) or "auth_token" not in data:
            raise ApiError(200, "Response did not contain an auth_token")
        return str(data["auth_token"])

    async def request_token_when_ready(
        self, timeout: float = 30, interval: float = 1
    ) -> str:
        """Retry request_token() until the pairing window opens or time runs out.

        This lets the user press Submit first and tap "Connect to API" afterwards
        (or the other way round) instead of racing a 30 second window.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            try:
                return await self.request_token()
            except PairingNotAllowed:
                if loop.time() >= deadline:
                    raise
                await asyncio.sleep(interval)

    # -------------------------------------------------------------------- reads

    async def get_info(self) -> DeviceInfo:
        """Return device info."""
        return DeviceInfo.from_api(await self._request("GET", "/"))

    async def get_state(self) -> LightState:
        """Return the light state."""
        return LightState.from_api(await self._request("GET", "/state"))

    async def get_effects(self) -> list[str]:
        """Return the available effect (scene) names."""
        data = await self._request("GET", "/effects/effectsList")
        return [str(e) for e in data] if isinstance(data, list) else []

    async def get_current_effect(self) -> str | None:
        """Return the active effect name, or None for a static colour."""
        data = await self._request("GET", "/effects/select")
        if isinstance(data, str):
            name = data.strip().strip('"')
        else:
            return None
        # Panels firmware reports "*Solid*" / "*Dynamic*" for non-named states.
        if not name or name.startswith("*"):
            return None
        return name

    # ------------------------------------------------------------------- writes

    async def select_effect(self, name: str) -> None:
        """Activate a named effect."""
        await self._request("PUT", "/effects", body={"select": name})

    async def set_on(self, on: bool) -> None:
        """Turn the light on or off."""
        await self._request("PUT", "/state", body={"on": {"value": on}})

    async def set_brightness(self, pct: float, duration: float | None = None) -> None:
        """Set brightness as a percentage (0-100)."""
        payload: dict[str, Any] = {"value": max(0, min(100, round(pct)))}
        if duration:
            payload["duration"] = max(1, round(duration))
        await self._request("PUT", "/state", body={"brightness": payload})

    async def set_hs(self, hue: float, saturation: float) -> None:
        """Set hue (0-360) and saturation (0-100)."""
        await self._request(
            "PUT",
            "/state",
            body={
                "hue": {"value": round(hue) % 361},
                "sat": {"value": max(0, min(100, round(saturation)))},
            },
        )

    async def set_color_temp(self, kelvin: int) -> None:
        """Set white colour temperature in Kelvin."""
        await self._request("PUT", "/state", body={"ct": {"value": int(kelvin)}})
