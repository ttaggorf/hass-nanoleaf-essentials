"""A mock Nanoleaf Matter Wi-Fi Essentials Open API server.

Behaviour is modelled on responses captured from a real NL72K6 rope light
(firmware 3.0.26): 403 on /new while the pairing window is closed, 200 with an
auth_token while it is open, 404 JSON on unknown paths, 204 on writes.
"""

from __future__ import annotations

import json

from aiohttp import web

TOKEN = "T" * 32
EFFECTS = [
    "Northern Lights",
    "Radiowave",
    "Vibe Out",
    "Cherry Blossom",
    "Shimmer",
    "Fireside",
    "Bright Skies",
    "Vapor Wave",
    "Cool Down",
    "Meteor Skies",
    "Ultraviolet",
]
INFO = {
    "name": "Nanoleaf Rope Light",
    "serialNo": "V0000000000TEST",
    "manufacturer": "Nanoleaf",
    "firmwareVersion": "3.0.26",
    "hardwareVersion": "1.1.0",
    "model": "NL72K6",
}


class MockDevice:
    """Holds device state and exposes an aiohttp app."""

    def __init__(self) -> None:
        self.pairing_open = False
        self.new_methods_allowed = {"POST"}  # set to {"GET"} to emulate 405 on POST
        self.on = True
        self.brightness = 51
        self.hue = 27
        self.sat = 42
        self.ct = 3597
        self.color_mode = "ct"
        self.effect: str | None = None
        self.effect_body_style = "json_string"  # or "bare"
        self.requests: list[tuple[str, str, object]] = []

    # ------------------------------------------------------------ helpers
    def state_json(self) -> dict:
        return {
            "on": {"value": self.on},
            "brightness": {"value": self.brightness, "max": 100, "min": 0},
            "hue": {"value": self.hue, "max": 360, "min": 0},
            "sat": {"value": self.sat, "max": 100, "min": 0},
            "ct": {"value": self.ct, "max": 6535, "min": 2127},
            "colorMode": "effect" if self.effect else self.color_mode,
        }

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_route("*", "/api/v1/new", self.handle_new)
        app.router.add_route("*", "/api/v1/{token}/{tail:.*}", self.handle_api)
        app.router.add_route("*", "/{tail:.*}", self.handle_unknown)
        return app

    @staticmethod
    def _json(data, status=200) -> web.Response:
        return web.Response(
            status=status, text=json.dumps(data), content_type="application/json"
        )

    # ----------------------------------------------------------- handlers
    async def handle_unknown(self, request: web.Request) -> web.Response:
        return self._json({"code": 404, "message": "Not found"}, 404)

    async def handle_new(self, request: web.Request) -> web.Response:
        self.requests.append((request.method, "/new", None))
        if request.method not in self.new_methods_allowed:
            return web.Response(status=405)
        if not self.pairing_open:
            return web.Response(status=403)
        return self._json({"auth_token": TOKEN})

    async def handle_api(self, request: web.Request) -> web.Response:
        if request.match_info["token"] != TOKEN:
            return web.Response(status=401)
        tail = request.match_info["tail"].rstrip("/")
        body = None
        if request.can_read_body:
            raw = await request.text()
            body = json.loads(raw) if raw else None
        self.requests.append((request.method, "/" + tail, body))

        if request.method == "GET":
            if tail == "":
                return self._json(INFO)
            if tail == "state":
                return self._json(self.state_json())
            if tail == "effects/effectsList":
                return self._json(EFFECTS)
            if tail == "effects/select":
                name = self.effect or "*Solid*"
                if self.effect_body_style == "bare":
                    return web.Response(text=name, content_type="application/json")
                return self._json(name)
        if request.method == "PUT":
            if tail == "effects":
                if body["select"] not in EFFECTS:
                    return web.Response(status=422)
                self.effect = body["select"]
                return web.Response(status=204)
            if tail == "state":
                if "on" in body:
                    self.on = body["on"]["value"]
                if "brightness" in body:
                    self.brightness = body["brightness"]["value"]
                if "hue" in body:
                    self.hue = body["hue"]["value"]
                    self.color_mode = "hs"
                    self.effect = None
                if "sat" in body:
                    self.sat = body["sat"]["value"]
                if "ct" in body:
                    self.ct = body["ct"]["value"]
                    self.color_mode = "ct"
                    self.effect = None
                return web.Response(status=204)
        return self._json({"code": 404, "message": "Not found"}, 404)
