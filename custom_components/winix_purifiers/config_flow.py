"""Config flow for Winix Purifiers."""

from __future__ import annotations

from typing import Any

import probatio
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import InvalidCredentialsError, WinixAuth, WinixAuthError
from .const import (
    CONF_FILTER_REPLACEMENT_THRESHOLD,
    CONF_LIVE_UPDATES,
    CONF_SCAN_INTERVAL,
    DEFAULT_FILTER_REPLACEMENT_THRESHOLD,
    DEFAULT_LIVE_UPDATES,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LOGGER,
    MIN_SCAN_INTERVAL,
    SEPARATE_ACCOUNT_GUIDE_URL,
)

CONF_USER_ID = "user_id"
CONF_REFRESH_TOKEN = "refresh_token"

PASSWORD_FIELD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

AUTH_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_USERNAME): str,
        probatio.Required(CONF_PASSWORD): PASSWORD_FIELD,
    }
)

REAUTH_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_PASSWORD): PASSWORD_FIELD,
    }
)


OPTIONS_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): probatio.All(
            int, probatio.Range(min=MIN_SCAN_INTERVAL)
        ),
        probatio.Required(
            CONF_FILTER_REPLACEMENT_THRESHOLD, default=DEFAULT_FILTER_REPLACEMENT_THRESHOLD
        ): probatio.All(int, probatio.Range(min=0, max=100)),
        probatio.Required(CONF_LIVE_UPDATES, default=DEFAULT_LIVE_UPDATES): bool,
    }
)


class WinixPurifiersConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle config flow for Winix Purifiers."""

    VERSION = 1

    _reauth_username: str = ""

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> WinixPurifiersOptionsFlow:
        """Create the options flow."""
        return WinixPurifiersOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the initial user setup step."""
        if user_input is None:
            return self._show_sign_in()

        errors: dict[str, str] = {}

        username = user_input[CONF_USERNAME]
        password = user_input[CONF_PASSWORD]

        try:
            auth = await self.hass.async_add_executor_job(WinixAuth.login, username, password)
        except InvalidCredentialsError as err:
            LOGGER.error("config_flow:async_step_user() auth error: %s", err)
            errors["base"] = "invalid_auth"
            return self._show_sign_in(errors)
        except WinixAuthError as err:
            LOGGER.error("config_flow:async_step_user() could not reach Winix: %s", err)
            errors["base"] = "cannot_connect"
            return self._show_sign_in(errors)
        except Exception as err:
            LOGGER.exception("config_flow:async_step_user() unexpected error: %s", err)
            errors["base"] = "unknown"
            return self._show_sign_in(errors)

        await self.async_set_unique_id(username.lower())
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=username,
            data={
                CONF_USERNAME: username,
                CONF_PASSWORD: password,
                CONF_USER_ID: auth.user_id,
                CONF_REFRESH_TOKEN: auth.refresh_token,
            },
        )

    def _show_sign_in(self, errors: dict[str, str] | None = None) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="user",
            data_schema=AUTH_SCHEMA,
            errors=errors,
            description_placeholders={"guide_url": SEPARATE_ACCOUNT_GUIDE_URL},
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Handle reauth when token expires."""
        self._reauth_username = entry_data[CONF_USERNAME]
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reauth password re-entry."""
        if user_input is None:
            return self.async_show_form(
                step_id="reauth_confirm",
                data_schema=REAUTH_SCHEMA,
                description_placeholders={"username": self._reauth_username},
            )

        errors: dict[str, str] = {}
        password = user_input[CONF_PASSWORD]

        try:
            auth = await self.hass.async_add_executor_job(
                WinixAuth.login, self._reauth_username, password
            )
        except InvalidCredentialsError:
            errors["base"] = "invalid_auth"
            return self.async_show_form(
                step_id="reauth_confirm",
                data_schema=REAUTH_SCHEMA,
                errors=errors,
            )
        except WinixAuthError as err:
            LOGGER.error("config_flow:reauth_confirm() could not reach Winix: %s", err)
            errors["base"] = "cannot_connect"
            return self.async_show_form(
                step_id="reauth_confirm",
                data_schema=REAUTH_SCHEMA,
                errors=errors,
            )
        except Exception:
            LOGGER.exception("config_flow:reauth_confirm() unexpected error")
            errors["base"] = "unknown"
            return self.async_show_form(
                step_id="reauth_confirm",
                data_schema=REAUTH_SCHEMA,
                errors=errors,
            )

        reauth_entry = self._get_reauth_entry()
        return self.async_update_reload_and_abort(
            reauth_entry,
            data={
                CONF_USERNAME: self._reauth_username,
                CONF_PASSWORD: password,
                CONF_USER_ID: auth.user_id,
                CONF_REFRESH_TOKEN: auth.refresh_token,
            },
        )


class WinixPurifiersOptionsFlow(OptionsFlowWithReload):
    """Handle options for Winix Purifiers."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )
