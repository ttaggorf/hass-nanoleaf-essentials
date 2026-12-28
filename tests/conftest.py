"""Shared fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

import aiohttp
import pytest
import pytest_asyncio
from aiohttp.test_utils import TestServer

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from mock_device import MockDevice, TOKEN  # noqa: E402


@pytest.fixture(autouse=True)
def _allow_localhost_sockets(socket_enabled):
    """The HA test harness blocks sockets; the mock device needs localhost."""


@pytest_asyncio.fixture
async def device(socket_enabled):
    """Run the mock device and yield (MockDevice, host, port)."""
    mock = MockDevice()
    server = TestServer(mock.app())
    await server.start_server()
    try:
        yield mock, server.host, server.port
    finally:
        await server.close()


@pytest_asyncio.fixture
async def session(socket_enabled):
    async with aiohttp.ClientSession() as s:
        yield s


@pytest.fixture
def token() -> str:
    return TOKEN
