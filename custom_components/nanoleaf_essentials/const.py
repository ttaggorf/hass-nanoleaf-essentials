"""Constants for the Nanoleaf Essentials (Matter Wi-Fi Open API) integration."""

from datetime import timedelta

DOMAIN = "nanoleaf_essentials"

CONF_TOKEN = "token"

SCAN_INTERVAL = timedelta(seconds=10)
# The effect list rarely changes, so refresh it far less often than the state.
EFFECTS_REFRESH_INTERVAL = timedelta(minutes=10)

# While pairing, keep asking for a token until the user taps "Connect to API".
PAIRING_TIMEOUT = 30  # seconds
PAIRING_INTERVAL = 1  # seconds between attempts
