<p align="center">
  <img src="https://raw.githubusercontent.com/regaw-leinad/homeassistant-winix-purifiers/main/custom_components/winix_purifiers/brand/icon.png" alt="Winix" width="120">
</p>

<h1 align="center">Winix Air Purifiers for Home Assistant</h1>

<p align="center">
  Control and monitor your Winix air purifiers, with changes showing up in Home Assistant the moment they happen.
</p>

<p align="center">
  <a href="https://github.com/regaw-leinad/homeassistant-winix-purifiers/releases"><img src="https://img.shields.io/github/v/release/regaw-leinad/homeassistant-winix-purifiers?style=for-the-badge" alt="Release"></a>
  <a href="https://github.com/regaw-leinad/homeassistant-winix-purifiers/actions/workflows/validate.yml"><img src="https://img.shields.io/github/actions/workflow/status/regaw-leinad/homeassistant-winix-purifiers/validate.yml?branch=main&style=for-the-badge&label=validate" alt="Validate"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/regaw-leinad/homeassistant-winix-purifiers?style=for-the-badge" alt="License"></a>
</p>

## Highlights

- **Live updates.** Press a button on the purifier, change something in the Winix app, or let Auto mode ramp the fan up, and Home Assistant follows within a second or two. No waiting on a poll.
- **Works with any Wi-Fi Winix purifier.** Each purifier's entities are built from what it reports, so there is no supported-models list to wait on.
- **Everything the purifier can do.** Power, fan speed, Auto and Sleep, PlasmaWave, and on models that have them: display brightness, child lock, timer, pollution lamp and UV.
- **Sensors made for automations.** Air quality, PM2.5, ambient light and filter life, plus an alert when the filter is due.
- **Knows when a purifier is offline.** An unplugged purifier turns unavailable within about a minute instead of showing its last state.
- **Looks after itself.** If the live connection drops, polling takes over and hands back when it returns. Brief Winix outages don't make your purifiers unavailable.

Built by the maintainer of [homebridge-winix-purifiers](https://github.com/regaw-leinad/homebridge-winix-purifiers).

## Before you start

> [!IMPORTANT]
> **Use a separate Winix account for Home Assistant.** Winix allows one active session per account, so sharing an account between the Winix app and Home Assistant keeps logging one of them out.
>
> 1. Create a second Winix account with a different email.
> 2. In the Winix app, share your purifiers from your main account to the new one.
> 3. Use the new account when you set up this integration.
>
> It's a tedious one-time step, and it saves you from fixing logins over and over.

## Installation

### Marketplace (recommended)

[![Open this repository in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=regaw-leinad&repository=homeassistant-winix-purifiers&category=integration)

Use the button above, or add it by hand:

1. In Home Assistant, open **Settings > Marketplace** and select **Add from link**.
2. Paste `https://github.com/regaw-leinad/homeassistant-winix-purifiers` as the GitHub link and choose **Integration** as the type. Home Assistant asks you to connect GitHub first if you haven't.
3. Select **Install**, then restart Home Assistant.

On Home Assistant versions before 2026.11, add the same link as a custom repository in HACS.

### Manual

1. Copy the `custom_components/winix_purifiers` folder into your Home Assistant `config/custom_components/` folder.
2. Restart Home Assistant.

## Setup

[![Add the integration to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=winix_purifiers)

1. Go to **Settings > Devices & Services > Add Integration**, or use the button above.
2. Search for **Winix Air Purifiers**.
3. Sign in with your Winix account email and password.

Every purifier on the account is added as its own device.

## What you get

Each purifier becomes a device with these entities. The ones marked *model-dependent* appear only when the purifier reports them.

| Entity | Type | Notes |
|--------|------|-------|
| Fan | Control | Power, four speeds (Low, Medium, High, Turbo), Auto and Sleep presets |
| PlasmaWave | Control | On/off, independent of fan mode |
| Air Quality | Sensor | AQI value (25 Good, 75 Fair, 150 Poor, 200 Very Poor) |
| PM1, PM2.5, PM10 | Sensor | µg/m³, *model-dependent* |
| Carbon Dioxide | Sensor | ppm, *model-dependent* |
| Air Purification Index | Sensor | Percent, *model-dependent* |
| Ambient Light | Sensor | Lux, *model-dependent* |
| Filter Life | Diagnostic | Percent remaining, from the filter period Winix reports for the purifier |
| Filter Replacement | Diagnostic | Problem alert when filter life drops below your threshold |
| Fan Speed | Diagnostic | Current speed as a percentage, for graphing |
| Mode | Diagnostic | Auto, Manual or Sleep, so mode changes show in history |
| Fan RPM | Diagnostic | *Model-dependent* |
| Filter Door, Filter Missing | Diagnostic | *Model-dependent* |
| Display Brightness | Configuration | Off, Low, Medium, High, *model-dependent* |
| Child Lock | Configuration | *Model-dependent* |
| Timer | Configuration | Power-off timer: Off, 1h, 2h, 4h, 8h, 12h, *model-dependent* |
| Pollution Lamp | Configuration | Air quality indicator light, *model-dependent* |
| UV Sterilization | Configuration | *Model-dependent* |

## Options

Open **Settings > Devices & Services > Winix Air Purifiers > Configure**.

| Option | Default | What it does |
|--------|---------|--------------|
| Live updates | On | Listens for changes from Winix as they happen. Turn it off to use polling only. |
| Poll interval | 90 seconds | How often to ask Winix for status when polling. It can be raised but not lowered, because Winix rate limits status requests per purifier. |
| Filter replacement alert threshold | 10% | Filter life below this turns on the Filter Replacement alert. |

## Supported models

Any Wi-Fi Winix purifier should work, including models not listed here, because features are detected from the purifier itself. Power, mode, fan speed, air quality and filter life are available on every model.

<details>
<summary>Known models and their extra features</summary>

| Model | PlasmaWave | Brightness | Child Lock | Timer | Pollution Lamp |
|-------|------------|------------|------------|-------|----------------|
| C5 | Yes | - | - | - | - |
| C545 | Yes | - | - | - | - |
| C610 | Yes | Yes | Yes | - | - |
| C909 | Yes | - | - | - | - |
| 5510 / 5520 | Yes | - | - | - | - |
| 9800 | Yes | - | - | - | - |
| AM90 | Yes | - | - | - | - |
| T500 | Yes | - | - | - | - |
| T800 | Yes | Yes | - | - | - |
| T810 / T830 | Yes | Yes | - | - | - |
| T1000 | - | - | Yes | - | - |
| Tower Q | Yes | - | - | - | - |
| Tower Prime | - | - | - | - | - |
| Tower Prime+ | - | - | Yes | - | - |
| Tower XQ / XQ PRO | Yes | - | Yes | Yes | Yes |
| HR1000 | Yes | - | Yes | Yes | Yes |
| NK105 | Yes | - | - | - | Yes |
| T1 | Yes | - | - | Yes | - |
| WXAP800 | Yes | Yes | - | - | - |
| ZERO 360 | Yes | Yes | - | - | - |
| ZERO+ | Yes | - | Yes | Yes | - |
| TITAN | Yes | - | - | Yes | - |
| XLC | Yes | - | - | - | - |
| MASTER(S) | - | - | Yes | Yes | - |

</details>

## How updates work

The integration keeps a live connection to Winix, the same one the Winix app uses. Winix pushes a message whenever a purifier changes, and Home Assistant applies it right away. Every 5 minutes it also asks each purifier for a full reading, to pick up slow drift in the sensors.

If the live connection can't be opened, or stays down for a couple of minutes, the integration polls instead (every 90 seconds by default) and switches back on its own when the connection returns. Your own changes from Home Assistant always show immediately.

## Troubleshooting

<details>
<summary><b>A purifier shows as unavailable</b></summary>

Winix reports it isn't connected, usually because it's unplugged or off Wi-Fi. The log says `<name> is not connected to Winix`. Check the purifier in the Winix app.

</details>

<details>
<summary><b>The log says a purifier is not answering live update requests</b></summary>

If the Winix app can still reach that purifier, turn off **Live updates** in the integration's options and [open an issue](https://github.com/regaw-leinad/homeassistant-winix-purifiers/issues) with your model.

</details>

<details>
<summary><b>I keep getting logged out, or purifiers stop responding</b></summary>

This is usually the one-session limit. Use a [separate Winix account](#before-you-start). If you already do, remove and re-add the integration to force a fresh login.

</details>

<details>
<summary><b>The log shows "Error fetching" lines</b></summary>

Those are brief Winix outages while polling. Purifiers keep their last state and stay available, and the log shows `recovered` when Winix answers again.

</details>

## Related projects

- [homebridge-winix-purifiers](https://github.com/regaw-leinad/homebridge-winix-purifiers): the same purifiers in Apple Home, through Homebridge.
- [winix-api](https://github.com/regaw-leinad/winix-api): the TypeScript library behind the Homebridge plugin.

## License

[MIT](LICENSE)
