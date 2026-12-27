"""Winix Air Purifiers integration for Home Assistant."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from uuid import uuid4

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from .api import (
    Airflow,
    DeviceStatus,
    InvalidCredentialsError,
    MobileSessionInvalidError,
    Mode,
    ModelCapabilities,
    PahoMqttConnector,
    Plasmawave,
    Power,
    RefreshTokenExpiredError,
    WinixAccount,
    WinixDevice,
    WinixDeviceClient,
    WinixError,
    WinixEventStream,
)
from .catalog import CHECK_INTERVAL as CATALOG_CHECK_INTERVAL
from .catalog import ModelCatalog
from .config_flow import CONF_REFRESH_TOKEN, CONF_USER_ID
from .const import (
    CONF_CLIENT_INSTANCE_ID,
    CONF_LIVE_UPDATES,
    CONF_SCAN_INTERVAL,
    DEFAULT_LIVE_UPDATES,
    DEFAULT_SCAN_INTERVAL,
    DEVICE_REFRESH_COOLDOWN,
    DEVICE_REFRESH_INTERVAL,
    DOMAIN,
    LOGGER,
    MIN_SCAN_INTERVAL,
)
from .coordinator import (
    HoldFactory,
    PersistentLockFactory,
    WinixDeviceCoordinator,
    WinixDeviceData,
)
from .device_list import AccountChanges, DeviceListRefresher, is_purifier, only_purifiers
from .gas_sensor_migration import migrate_gas_sensor
from .hold_storage import HoldStorage
from .persistent_child_lock import PersistentChildLock
from .session import WinixSession
from .settings_hold import HoldSettings, SettingsHold
from .status import (
    FailoverSettings,
    FailoverStatusSource,
    LiveSettings,
    LiveStatusSource,
    PollingSettings,
    PollingStatusSource,
    PurifierSightings,
    StatusSource,
    WatchedDevice,
)
from .status.timer import Timer
from .update_mode import POLLING, UpdateMode

HOLD_SETTINGS = HoldSettings()
PERSISTENT_LOCKS = "persistent_locks"

PLATFORMS = [
    Platform.FAN,
    Platform.SWITCH,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SELECT,
    Platform.EVENT,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Winix Purifiers from a config entry."""
    session = async_get_clientsession(hass)

    username = entry.data[CONF_USERNAME]
    password = entry.data[CONF_PASSWORD]
    refresh_token = entry.data.get(CONF_REFRESH_TOKEN, "")
    user_id = entry.data.get(CONF_USER_ID, "")

    # Try existing refresh token first, fall back to full login
    account = await _create_account(hass, session, username, password, refresh_token, user_id)

    try:
        devices = await account.get_devices()
    except MobileSessionInvalidError:
        LOGGER.debug("init:async_setup_entry() mobile session invalidated, logging in again")
        account = await _login(hass, session, username, password)
        devices = await _get_devices(account)
    except WinixError as err:
        raise ConfigEntryNotReady(f"Failed to fetch devices: {err}") from err

    for device in devices:
        if not is_purifier(device):
            LOGGER.info(
                "Skipping %s: a %s is not an air purifier", device.device_alias, device.model_name
            )
    devices = only_purifiers(devices)

    if not devices:
        LOGGER.warning("init:async_setup_entry() no devices found on the Winix account")

    # Persist updated tokens
    new_auth = account.auth
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_REFRESH_TOKEN: new_auth.refresh_token,
            CONF_USER_ID: new_auth.user_id,
            CONF_CLIENT_INSTANCE_ID: entry.data.get(CONF_CLIENT_INSTANCE_ID) or uuid4().hex,
        },
    )

    identity_id = account.identity_id
    winix = WinixSession(account, lambda: _log_in_again(hass, entry))
    changes = AccountChanges(hass, entry, DEVICE_REFRESH_COOLDOWN)
    source, updates = _create_status_source(hass, entry, winix, changes)
    holds = HoldStorage(hass, entry.entry_id)
    await holds.async_load()
    entry.async_on_unload(holds.async_save)
    persistent_locks = HoldStorage(hass, entry.entry_id, PERSISTENT_LOCKS)
    await persistent_locks.async_load()
    entry.async_on_unload(persistent_locks.async_save)
    catalog = ModelCatalog(_catalog_store(hass, entry.entry_id), winix.get_model_catalog)
    await catalog.load()
    await catalog.refresh_if_stale()
    entry.async_on_unload(
        async_track_time_interval(hass, catalog.refresh_if_stale, CATALOG_CHECK_INTERVAL)
    )

    coordinators: dict[str, WinixDeviceCoordinator] = {}
    for device in devices:
        device_data = WinixDeviceData(
            info=device,
            status=DeviceStatus(
                power=Power.OFF,
                mode=Mode.AUTO,
                airflow=Airflow.LOW,
                plasmawave=Plasmawave.OFF,
                filter_hours=0,
            ),
            capabilities=ModelCapabilities(model_name=device.model_name),
            client=WinixDeviceClient(session, device.device_id, identity_id),
            catalog=catalog,
        )

        coordinators[device.device_id] = WinixDeviceCoordinator(
            hass,
            entry,
            device_data,
            source,
            updates,
            _hold_factory(hass, holds, device),
            _persistent_lock_factory(persistent_locks, device),
        )

    entry.async_on_unload(source.stop)
    await source.start(lambda available: LOGGER.debug("init: status available=%s", available))
    # The first full report also records which model-specific entities a device supports.
    await asyncio.gather(
        *(
            source.watch(WatchedDevice(c.data.info.device_alias, c.data.client, c))
            for c in coordinators.values()
        )
    )

    for coordinator in coordinators.values():
        migrate_gas_sensor(hass, coordinator.data.info.mac.lower(), coordinator.data.capabilities)

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinators
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    for coordinator in coordinators.values():
        if not coordinator.data.capabilities.available_attributes:
            _reload_when_capabilities_known(hass, entry, coordinator)

    refresher = DeviceListRefresher(hass, entry, winix, coordinators, changes)
    entry.async_on_unload(
        async_track_time_interval(hass, refresher.refresh, DEVICE_REFRESH_INTERVAL)
    )
    changes.serve(refresher.refresh)

    return True


def _create_status_source(
    hass: HomeAssistant,
    entry: ConfigEntry,
    account: WinixSession,
    sightings: PurifierSightings,
) -> tuple[StatusSource, UpdateMode]:
    scan_interval = max(
        entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL), MIN_SCAN_INTERVAL
    )
    polling = PollingStatusSource(hass, entry, PollingSettings(timedelta(seconds=scan_interval)))
    if not entry.options.get(CONF_LIVE_UPDATES, DEFAULT_LIVE_UPDATES):
        return polling, UpdateMode(scan_interval, POLLING)

    updates = UpdateMode(scan_interval)
    stream = WinixEventStream(account, PahoMqttConnector(), entry.data[CONF_CLIENT_INSTANCE_ID])
    live = LiveStatusSource(hass, entry, stream, LiveSettings(), sightings)
    failover = FailoverStatusSource(
        hass, entry, [live, polling], FailoverSettings(), updates.changed
    )
    return failover, updates


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await HoldStorage(hass, entry.entry_id).async_remove()
    await HoldStorage(hass, entry.entry_id, PERSISTENT_LOCKS).async_remove()
    await _catalog_store(hass, entry.entry_id).async_remove()


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Allow removal of a device if it's no longer in the account's device list."""
    coordinators: dict[str, WinixDeviceCoordinator] = hass.data[DOMAIN][entry.entry_id]
    # Allow removal if no coordinator exists for this device (it's stale)
    return not any(
        identifier
        for identifier in device_entry.identifiers
        if identifier[0] == DOMAIN
        and any(c.data.info.mac.lower() == identifier[1] for c in coordinators.values())
    )


async def _create_account(
    hass: HomeAssistant,
    session,
    username: str,
    password: str,
    refresh_token: str,
    user_id: str,
) -> WinixAccount:
    """Create a WinixAccount, trying refresh token first then full login."""
    if refresh_token and user_id:
        try:
            return await WinixAccount.from_existing_auth(
                session,
                username,
                refresh_token,
                user_id,
                refresh_fn=hass.async_add_executor_job,
            )
        except RefreshTokenExpiredError:
            LOGGER.debug("init:_create_account() refresh token expired, re-logging in")
        except Exception:
            LOGGER.debug("init:_create_account() refresh failed, trying full login")

    return await _login(hass, session, username, password)


async def _login(hass: HomeAssistant, session, username: str, password: str) -> WinixAccount:
    """Log in with the password. Only rejected credentials need the user; the rest retries."""
    try:
        return await WinixAccount.from_credentials(
            session,
            username,
            password,
            login_fn=hass.async_add_executor_job,
        )
    except InvalidCredentialsError as err:
        raise ConfigEntryAuthFailed("Winix rejected the username or password") from err
    except Exception as err:
        raise ConfigEntryNotReady(f"Failed to log in to Winix: {err}") from err


async def _log_in_again(hass: HomeAssistant, entry: ConfigEntry) -> WinixAccount:
    """Log in with the saved password while running. If it's rejected, ask for a new one."""
    try:
        account = await WinixAccount.from_credentials(
            async_get_clientsession(hass),
            entry.data[CONF_USERNAME],
            entry.data[CONF_PASSWORD],
            login_fn=hass.async_add_executor_job,
        )
    except InvalidCredentialsError:
        entry.async_start_reauth(hass)
        raise

    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_REFRESH_TOKEN: account.auth.refresh_token,
            CONF_USER_ID: account.auth.user_id,
        },
    )
    return account


async def _get_devices(account: WinixAccount) -> list[WinixDevice]:
    try:
        return await account.get_devices()
    except WinixError as err:
        raise ConfigEntryNotReady(f"Failed to fetch devices: {err}") from err


def _catalog_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.{entry_id}.model_catalog")


def _persistent_lock_factory(locks: HoldStorage, device: WinixDevice) -> PersistentLockFactory:
    return lambda purifier: PersistentChildLock(
        device.device_alias, purifier, locks.for_purifier(device.mac.lower())
    )


def _hold_factory(hass: HomeAssistant, holds: HoldStorage, device: WinixDevice) -> HoldFactory:
    return lambda purifier: SettingsHold(
        device.device_alias,
        purifier,
        holds.for_purifier(device.mac.lower()),
        Timer(hass),
        HOLD_SETTINGS,
        hass.loop.time,
    )


def _reload_when_capabilities_known(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: WinixDeviceCoordinator
) -> None:
    """Model-specific entities need one full reading; reload once a late device answers."""
    reloading = False

    @callback
    def _check() -> None:
        nonlocal reloading
        if not reloading and coordinator.data.capabilities.available_attributes:
            reloading = True
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(coordinator.async_add_listener(_check))
