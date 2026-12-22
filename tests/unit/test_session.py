"""Logging in again when the saved Winix sign-in stops working."""

from __future__ import annotations

import pytest

from custom_components.winix_purifiers.api import (
    AwsCredentials,
    MobileSessionInvalidError,
    RefreshTokenExpiredError,
    UpstreamUnavailableError,
    WinixDevice,
)
from custom_components.winix_purifiers.session import (
    MIN_TAKEOVER_LOGIN_INTERVAL_SECONDS,
    WinixSession,
)

from .conftest import aws_credentials, winix_device

DEVICES = [winix_device("A1B2C3D4E5F6_office", "Office", "A1B2C3D4E5F6")]
TAKEN_OVER = MobileSessionInvalidError("MULTI LOGIN")


class FakeAccount:
    identity_id = "us-east-1:identity-1"

    def __init__(self, *answers: Exception | None) -> None:
        """One answer per call, in order: an error to raise, or None to succeed."""
        self._answers = list(answers)

    async def get_devices(self) -> list[WinixDevice]:
        self._fail_if_queued()
        return DEVICES

    async def get_aws_credentials(self) -> AwsCredentials:
        self._fail_if_queued()
        return aws_credentials()

    def _fail_if_queued(self) -> None:
        answer = self._answers.pop(0) if self._answers else None
        if answer:
            raise answer


class Logins:
    def __init__(self, *accounts: FakeAccount) -> None:
        self._accounts = list(accounts)
        self.count = 0

    async def __call__(self) -> FakeAccount:
        self.count += 1
        return self._accounts.pop(0)


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


async def test_a_working_sign_in_is_left_alone() -> None:
    logins = Logins()
    session = WinixSession(FakeAccount(), logins)

    assert await session.get_devices() == DEVICES
    assert await session.get_aws_credentials() == aws_credentials()
    assert logins.count == 0


async def test_expired_sign_in_logs_in_again_for_the_live_connection() -> None:
    logins = Logins(FakeAccount())
    session = WinixSession(FakeAccount(RefreshTokenExpiredError("expired")), logins)

    assert await session.get_aws_credentials() == aws_credentials()
    assert logins.count == 1


async def test_expired_sign_in_logs_in_again_for_the_purifier_list() -> None:
    logins = Logins(FakeAccount())
    session = WinixSession(FakeAccount(RefreshTokenExpiredError("expired")), logins)

    assert await session.get_devices() == DEVICES
    assert logins.count == 1


async def test_session_taken_over_elsewhere_is_taken_back_once() -> None:
    clock = Clock()
    logins = Logins(FakeAccount(None, TAKEN_OVER, TAKEN_OVER), FakeAccount())
    session = WinixSession(FakeAccount(TAKEN_OVER), logins, clock)

    assert await session.get_devices() == DEVICES
    with pytest.raises(MobileSessionInvalidError):
        await session.get_devices()
    assert logins.count == 1

    clock.now = MIN_TAKEOVER_LOGIN_INTERVAL_SECONDS
    assert await session.get_devices() == DEVICES
    assert logins.count == 2


async def test_winix_outage_does_not_log_in_again() -> None:
    logins = Logins()
    session = WinixSession(FakeAccount(UpstreamUnavailableError("HTTP 503")), logins)

    with pytest.raises(UpstreamUnavailableError):
        await session.get_devices()
    assert logins.count == 0
