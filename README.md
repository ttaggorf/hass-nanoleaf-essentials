# Nanoleaf Essentials (Matter Wi-Fi Open API) for Home Assistant

Home Assistant's built-in Nanoleaf integration does not support the **Matter
Wi-Fi Essentials** family, and the Matter integration only exposes them as a plain
colour light: **no scenes/effects**. These devices do have a local REST API
(Nanoleaf's "Matter Wi-Fi Essentials Open API", port 16021, firmware 3.0.10+).
This custom integration uses it to give you a proper light entity with the
device's **named effects (scenes)**, brightness and colour.

Developed against a Nanoleaf Matter Smart Rope Light (NL72K6, firmware 3.0.26).
Other Matter **Wi-Fi** Essentials products that expose the same API should work
but are untested. Thread-only Essentials devices do not have this API.

## Features

- Light entity with `effect_list` (the scenes from the Nanoleaf app, e.g.
  `Vapor Wave`), brightness, colour (hue/saturation) and colour temperature
- Pairing from the UI (uses **Connect to API** in the Nanoleaf app)
- Re-authentication flow if the token is ever revoked
- Local polling every 10 s, no cloud
- Its own domain (`nanoleaf_essentials`) so it never conflicts with the built-in
  `nanoleaf` integration or your Matter entry. You can run it alongside Matter.

## Requirements

- The device is on your Wi-Fi and set up in the Nanoleaf app
- Firmware 3.0.10 or newer
- Home Assistant can reach `http://<device-ip>:16021` (check VLAN/firewall rules).
  Give the device a DHCP reservation.

## Install

**HACS (custom repository):** HACS → ⋮ → Custom repositories → add this repo as
type *Integration* → download → restart Home Assistant.

**Manual:** copy `custom_components/nanoleaf_essentials` into your HA
`config/custom_components/` folder and restart.

## Set up

1. Settings → Devices & Services → Add Integration → **Nanoleaf Essentials (Matter Wi-Fi Open API)**
2. Enter the device IP address.
3. When prompted, press **Submit**, then open the device's settings in the
   Nanoleaf app and tap **Connect to API**. Home Assistant waits up to 30
   seconds for the pairing window to open (tapping Connect to API first, then
   Submit, also works).

## Using effects

```yaml
action: light.turn_on
target:
  entity_id: light.nanoleaf_rope_light      # your entity id will differ
data:
  effect: Vapor Wave
  brightness_pct: 20
```

Effects are applied first and brightness second, so the brightness you ask for
is the one you get. Setting a colour or colour temperature ends the effect.

Scene example:

```yaml
- id: office_night
  name: Office Night
  entities:
    light.nanoleaf_rope_light:
      state: "on"
      brightness: 51
      effect: Vapor Wave
```

### Entering a token manually

If pairing is awkward (timing, a script, or you already have a token), put the
token in the optional **Access token** field on the first screen. Home Assistant
checks it against the device and skips the pairing step. You can also paste a
new token when re-authentication is requested.

You can fetch a token yourself from any machine that can reach the device. Tap
**Connect to API** in the Nanoleaf app, then within 30 seconds:

```
curl -X POST http://<device-ip>:16021/api/v1/new
```

The response contains `auth_token`. Treat it like a password.

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| "The device did not open its pairing window in time" | Press Submit again, then tap **Connect to API** in the Nanoleaf app within 30 s. |
| "Cannot connect" | Wrong IP, or HA cannot reach port 16021 (different VLAN/firewall). Test from the HA host: `curl -i http://<ip>:16021/` should return an HTTP 404 JSON reply. |
| Entities unavailable after a while | The device's IP changed. Add a DHCP reservation. |
| Effect name rejected | Names are case-sensitive; use exactly what the entity's `effect_list` shows. |

## Limitations

- No per-zone colour control (the API exposes the device as a single light here)
- No auto-discovery; you enter the IP address
- Effects cannot be created or edited from Home Assistant (use the Nanoleaf app)

## Development

```bash
python -m venv venv && . venv/bin/activate
pip install homeassistant pytest pytest-asyncio pytest-homeassistant-custom-component
pytest
```

The tests run the real client, entity, config flow and setup against a mock
device modelled on responses captured from a real NL72K6.

## Disclaimer

Not affiliated with or endorsed by Nanoleaf. Use at your own risk.
