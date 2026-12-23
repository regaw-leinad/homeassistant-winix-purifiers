<p align="center">
  <img src="https://raw.githubusercontent.com/regaw-leinad/homeassistant-winix-purifiers/main/custom_components/winix_purifiers/brand/icon.png" alt="Winix" width="120">
</p>

<h1 align="center">Winix Air Purifiers for Home Assistant</h1>

<p align="center">
  Control and monitor your Winix air purifiers in Home Assistant, with changes showing up the moment they happen.
</p>

<p align="center">
  By the maintainer of <a href="https://github.com/regaw-leinad/homebridge-winix-purifiers">homebridge-winix-purifiers</a>.
</p>

<p align="center">
  <a href="https://github.com/regaw-leinad/homeassistant-winix-purifiers/releases"><img src="https://img.shields.io/github/v/release/regaw-leinad/homeassistant-winix-purifiers?style=for-the-badge" alt="Release"></a>
  <a href="https://github.com/regaw-leinad/homeassistant-winix-purifiers/actions/workflows/validate.yml"><img src="https://img.shields.io/github/actions/workflow/status/regaw-leinad/homeassistant-winix-purifiers/validate.yml?branch=main&style=for-the-badge&label=validate" alt="Validate"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/regaw-leinad/homeassistant-winix-purifiers?style=for-the-badge" alt="License"></a>
</p>

- **Live device updates.** Change something on the purifier or in the Winix app and Home Assistant follows within a second or two, with no waiting on a poll.
- **Changes that stick.** Winix says yes to every command, even one the purifier ignores. The integration checks that each change took and sends it again if it didn't.
- **Works with any Wi-Fi Winix purifier.** Each one gets the entities it supports, so there is no model list to wait on.
- **Set up in a minute.** Sign in once and every purifier on your account is added.
- **Looks after itself.** It stays signed in, falls back to polling if the live connection drops, and marks an unplugged purifier unavailable instead of showing its last state.

## Getting started

> [!IMPORTANT]
> **Use a separate Winix account for Home Assistant.** Winix allows one active session per account, so sharing one with the Winix app keeps logging you out. [Here's how to set one up.](https://github.com/regaw-leinad/homeassistant-winix-purifiers/blob/main/docs/separate-winix-account.md)

### Install

[![Open this repository in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=regaw-leinad&repository=homeassistant-winix-purifiers&category=integration)

Use the button above, or add it by hand:

1. In Home Assistant, open **Settings > Marketplace** and select **Add from link**.
2. Paste `https://github.com/regaw-leinad/homeassistant-winix-purifiers` as the GitHub link and choose **Integration** as the type. Home Assistant asks you to connect GitHub first if you haven't.
3. Select **Install**, then restart Home Assistant.

On Home Assistant versions before 2026.11, add the same link as a custom repository in HACS. To install without either, copy the `custom_components/winix_purifiers` folder into your `config/custom_components/` folder and restart.

### Sign in

[![Add the integration to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=winix_purifiers)

1. Go to **Settings > Devices & Services > Add Integration**, or use the button above.
2. Search for **Winix Air Purifiers**.
3. Sign in with your Winix account email and password.

## What you get

Each purifier shows up as a device with a fan (power, four speeds, Auto and Sleep), filter life and a filter replacement alert.

The rest appear only on purifiers that have the feature.

| Entities | Notes |
|----------|-------|
| Air quality | Plus PM1, PM2.5, PM10, carbon dioxide and air purification index on purifiers that measure them |
| Ambient light | Lux |
| PlasmaWave | Switch |
| Display brightness, timer | Selects |
| Child lock, pollution lamp, UV | Switches |
| Fan speed, mode, fan RPM | Diagnostics, so changes show in history and graphs |
| Filter door, filter missing | Diagnostics |

The filter replacement alert turns on at 10% by default. Change it under **Settings > Devices & Services > Winix Air Purifiers > Configure**.

## Live device updates

The integration listens to Winix the same way the Winix app does, so a change on the purifier shows in Home Assistant right away. If that connection drops, the integration checks each purifier every 90 seconds instead and switches back on its own. Both can be changed in the integration's options.

## Changes that stick

A purifier ignores a command that arrives too soon after another one, and Winix still reports success. That is how a scene or automation ends up missing a setting. The integration sends changes one at a time, waits for the purifier to report each one, and sends it again if it didn't take. If the purifier never takes a change, the action fails with an error instead of showing a state that isn't real.

## Troubleshooting

<details>
<summary><b>I keep getting logged out, or purifiers stop responding</b></summary>

This is usually the one-session limit. Use a [separate Winix account](#getting-started). If you already do, remove and re-add the integration to force a fresh login.

</details>

<details>
<summary><b>A purifier shows as unavailable</b></summary>

Winix reports it isn't connected, usually because it's unplugged or off Wi-Fi. Check it in the Winix app.

</details>

<details>
<summary><b>The log says a purifier is not answering live update requests</b></summary>

If the Winix app can still reach that purifier, turn off **Live updates** in the integration's options and [open an issue](https://github.com/regaw-leinad/homeassistant-winix-purifiers/issues) with your model.

</details>

<details>
<summary><b>The log shows "Error fetching" lines</b></summary>

Those are brief Winix outages while polling. Purifiers keep their last state and stay available, and the log shows `recovered` when Winix answers again.

</details>

## More

- [Using a separate Winix account](https://github.com/regaw-leinad/homeassistant-winix-purifiers/blob/main/docs/separate-winix-account.md): the step-by-step.
- [Reporting a bug](https://github.com/regaw-leinad/homeassistant-winix-purifiers/blob/main/docs/reporting-a-bug.md): what to include and where to find it.
- [Winix Air Purifiers for Homebridge](https://github.com/regaw-leinad/homebridge-winix-purifiers): the same purifiers in Apple Home.

## License

[MIT](LICENSE)
