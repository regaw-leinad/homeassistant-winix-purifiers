"""Integration tests for device control, hits real Winix API."""

from __future__ import annotations

import asyncio

import aiohttp
import pytest

from custom_components.winix_purifiers.api.account import WinixAccount
from custom_components.winix_purifiers.api.client import WinixDeviceClient
from custom_components.winix_purifiers.api.device import Airflow, Mode, Power

# Device needs time to process commands before status API reflects changes
SETTLE_SECONDS = 8

pytestmark = pytest.mark.skipif(
    "not config.getoption('--run-integration', default=False)",
    reason="Integration tests require --run-integration flag and env vars",
)


async def settle():
    await asyncio.sleep(SETTLE_SECONDS)


async def _make_client(
    session: aiohttp.ClientSession,
    username: str,
    password: str,
    device_id: str,
) -> WinixDeviceClient:
    """Log in and build a WinixDeviceClient with a resolved identity id."""
    account = await WinixAccount.from_credentials(session, username, password)
    return WinixDeviceClient(session, device_id, account.identity_id)


class TestDeviceControl:
    """Test real device control operations."""

    async def test_get_status(self, winix_username: str, winix_password: str, winix_device_id: str):
        if not winix_username or not winix_password or not winix_device_id:
            pytest.skip("WINIX_USERNAME, WINIX_PASSWORD, and WINIX_DEVICE_ID required")

        async with aiohttp.ClientSession() as session:
            client = await _make_client(session, winix_username, winix_password, winix_device_id)
            status = await client.get_status()

            assert status.power in (Power.ON, Power.OFF)
            assert status.mode in (Mode.AUTO, Mode.MANUAL)
            assert status.airflow in tuple(Airflow)

    async def test_power_cycle(
        self, winix_username: str, winix_password: str, winix_device_id: str
    ):
        if not winix_username or not winix_password or not winix_device_id:
            pytest.skip("WINIX_USERNAME, WINIX_PASSWORD, and WINIX_DEVICE_ID required")

        async with aiohttp.ClientSession() as session:
            client = await _make_client(session, winix_username, winix_password, winix_device_id)

            # Save original state
            original = await client.get_status()

            # Turn off
            await client.set_power(Power.OFF)
            await settle()
            status = await client.get_status()
            assert status.power == Power.OFF

            # Turn on
            await client.set_power(Power.ON)
            await settle()
            status = await client.get_status()
            assert status.power == Power.ON

            # Restore original power state
            await client.set_power(original.power)
            await settle()
            restored = await client.get_status()
            assert restored.power == original.power

    async def test_mode_and_airflow(
        self, winix_username: str, winix_password: str, winix_device_id: str
    ):
        if not winix_username or not winix_password or not winix_device_id:
            pytest.skip("WINIX_USERNAME, WINIX_PASSWORD, and WINIX_DEVICE_ID required")

        async with aiohttp.ClientSession() as session:
            client = await _make_client(session, winix_username, winix_password, winix_device_id)

            # Save original state
            original = await client.get_status()

            # Set manual mode
            await client.set_mode(Mode.MANUAL)
            await settle()

            # Set high airflow
            await client.set_airflow(Airflow.HIGH)
            await settle()

            status = await client.get_status()
            assert status.mode == Mode.MANUAL
            assert status.airflow == Airflow.HIGH

            # Restore original state. In Auto the device drives airflow itself, and
            # an explicit set_airflow does not merely fail to stick: it kicks the
            # device back out of Auto into Manual. So only write airflow when the
            # original mode was Manual.
            await client.set_mode(original.mode)
            await settle()
            if original.mode == Mode.MANUAL:
                await client.set_airflow(original.airflow)
                await settle()
            await client.set_power(original.power)
            await settle()

            # Assert the restore actually took, so a silent failure to put the
            # device back cannot pass as green.
            restored = await client.get_status()
            assert restored.power == original.power
            assert restored.mode == original.mode
            if original.mode == Mode.MANUAL:
                assert restored.airflow == original.airflow
