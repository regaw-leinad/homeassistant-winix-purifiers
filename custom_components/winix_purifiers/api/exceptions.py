"""Winix API exceptions."""


class WinixError(Exception):
    """Base exception for Winix API errors."""


class WinixAuthError(WinixError):
    """Authentication error."""


class RefreshTokenExpiredError(WinixAuthError):
    """Refresh token has expired, re-login required."""


class InvalidCredentialsError(WinixAuthError):
    """Winix rejected the username or password."""


class WinixApiError(WinixError):
    """API call returned an error response."""

    def __init__(
        self,
        message: str,
        result_code: str = "",
        result_message: str = "",
    ) -> None:
        super().__init__(message)
        self.result_code = result_code
        self.result_message = result_message


class RateLimitError(WinixApiError):
    """Winix answered 403 or 429."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class UpstreamUnavailableError(WinixApiError):
    """Winix could not be reached or answered with a 5xx or malformed body."""


class NoDataError(WinixApiError):
    """Winix answered "no data" for the device."""


class DeviceNotConnectedError(WinixApiError):
    """Winix answered "device not connected"."""


class DeviceNotRegisteredError(WinixApiError):
    """Winix answered "device not registered"."""


class MobileSessionInvalidError(WinixApiError):
    """Winix dropped the mobile session, e.g. the account logged in elsewhere."""
