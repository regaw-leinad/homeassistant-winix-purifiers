"""Keeps the Winix sign-in working while Home Assistant runs."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

from .api import (
    AwsCredentials,
    MobileSessionInvalidError,
    RefreshTokenExpiredError,
    WinixDevice,
    WinixModel,
)

MIN_TAKEOVER_LOGIN_INTERVAL_SECONDS = 300


class Account(Protocol):
    @property
    def identity_id(self) -> str: ...

    async def get_devices(self) -> list[WinixDevice]: ...

    async def get_model_catalog(self) -> list[WinixModel]: ...

    async def get_aws_credentials(self) -> AwsCredentials: ...


class WinixSession:
    """An account that logs in again when its saved sign-in stops working."""

    def __init__(
        self,
        account: Account,
        login: Callable[[], Awaitable[Account]],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._account = account
        self._login = login
        self._clock = clock
        self._lock = asyncio.Lock()
        self._last_takeover_login: float | None = None

    @property
    def identity_id(self) -> str:
        return self._account.identity_id

    async def get_aws_credentials(self) -> AwsCredentials:
        async with self._lock:
            try:
                return await self._account.get_aws_credentials()
            except RefreshTokenExpiredError:
                self._account = await self._login()
                return await self._account.get_aws_credentials()

    async def get_devices(self) -> list[WinixDevice]:
        async with self._lock:
            try:
                return await self._account.get_devices()
            except RefreshTokenExpiredError:
                pass
            except MobileSessionInvalidError:
                # Another login took the session. Taking it straight back every time
                # would have the two logging each other out in a loop.
                if not self._may_take_session_back():
                    raise
                self._last_takeover_login = self._clock()

            self._account = await self._login()
            return await self._account.get_devices()

    async def get_model_catalog(self) -> list[WinixModel]:
        """No log-in on failure: labels are not worth taking the session back for."""
        return await self._account.get_model_catalog()

    def _may_take_session_back(self) -> bool:
        if self._last_takeover_login is None:
            return True
        return self._clock() - self._last_takeover_login >= MIN_TAKEOVER_LOGIN_INTERVAL_SECONDS
