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

- **Live updates.** Changes made on the purifier or in the Winix app show up in Home Assistant within a second or two.
- **No rate limit errors (429).** Status arrives over a live connection, not through the requests Winix limits.
- **Scenes and automations that just work.** Set several things on a purifier at once and all of them take effect.
- **Commands that stick.** Each change is checked on the purifier and sent again if it didn't take.
- **Any Wi-Fi Winix purifier.** Each one gets entities for the features it has, with no supported-model list to wait on.
- **Automatic discovery.** Every purifier on the Winix account is added, and ones you add later are picked up too.
- **Accurate status.** A purifier that is unplugged or off Wi-Fi shows as unavailable, not as its last state.

Working well for you? [A star on GitHub](https://github.com/regaw-leinad/homeassistant-winix-purifiers) helps other Winix owners find it.

## Getting started

> [!IMPORTANT]
> **Use a separate Winix account for Home Assistant.** Winix allows one active session per account, so sharing one with the Winix app keeps logging you out. [Here's how to set one up.](https://github.com/regaw-leinad/homeassistant-winix-purifiers/blob/main/docs/separate-winix-account.md)

1. **Install.** In Home Assistant, open **Settings > Marketplace**, search for **Winix Air Purifiers** and select **Install**.

   [![Open this repository in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=regaw-leinad&repository=homeassistant-winix-purifiers&category=integration)

2. **Restart** Home Assistant when it asks.

3. **Sign in.** Go to **Settings > Devices & services > Add integration**, search for **Winix Air Purifiers** and sign in with your Winix account email and password.

   [![Add the integration to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=winix_purifiers)

On Home Assistant before 2026.11, search for it in HACS instead.

## What you get

Each purifier shows up as a device with a fan (power, the speeds your model has, Auto and Sleep), filter life and a filter replacement alert.

The rest appear only on purifiers that have the feature.

| Entities | Notes |
|----------|-------|
| Air quality | Good, Average, Fair or Poor, the level the purifier's light shows. Plus PM1, PM2.5, PM10, carbon dioxide and air purification index on purifiers that measure them |
| Ambient light | Lux |
| PlasmaWave | Switch |
| Display brightness, timer | Selects |
| Child lock, pollution lamp, UV | Switches |
| Persistent child lock | Switch, on purifiers with a child lock. Locks the purifier again when it clears its child lock by turning off |
| Virtual child lock | Switch, on purifiers without a child lock. Plus an event each time it puts settings back, for Activity and automations |
| Fan speed, mode, fan RPM, gas sensor | Diagnostics, so changes show in history and graphs |
| Filter door, filter missing | Diagnostics |
| Connection | Diagnostic. Connected, Wi-Fi turned off, or connection lost |
| Status updates | Diagnostic. Live or polling |

The filter replacement alert turns on at 10% by default. Change it under **Settings > Devices & services > Winix Air Purifiers > Configure**.

<details>
<summary><b>How the persistent child lock works</b></summary>

Some purifiers clear their child lock when they are turned off, so a locked purifier that an automation or the Winix app turns off comes back unlocked. While the switch is on, the child lock is put back as soon as the purifier clears it.

- It only puts back a lock that was on when the purifier turned off.
- Unlocking still works. Turn the child lock off in Home Assistant or the Winix app, or hold the lock button on the purifier while it is running, and it stays unlocked.
- A purifier that is off can still be turned on with its power button. It comes on locked.
- On a purifier that keeps its child lock through turning off, the switch has nothing to do.

</details>

<details>
<summary><b>How the virtual child lock works</b></summary>

For a purifier that has no child lock and whose buttons get pressed by small hands. While the switch is on, the purifier is kept at the power, mode, fan speed and PlasmaWave it had when you turned the switch on. A change made with its buttons is put back a few seconds later.

- Changes from Home Assistant, scenes and automations still work, and become the settings that are kept.
- It does not stop the press. The purifier changes, then changes back.
- Changes from the Winix app are put back too. They look the same as a button press.
- In Auto, the purifier still picks its own fan speed. When it drops to Sleep speed in a dark room and turns PlasmaWave off, that is left alone too.
- It can't put back the Wi-Fi button. A purifier taken off Wi-Fi shows as unavailable until someone presses that button again.

</details>

## Live device updates

The integration listens to Winix the same way the Winix app does, so a change on the purifier shows in Home Assistant right away. If that connection drops, the integration checks each purifier every 90 seconds instead and switches back on its own. Both can be changed in the integration's options.

## Troubleshooting

<details>
<summary><b>I keep getting logged out, or purifiers stop responding</b></summary>

This is usually the one-session limit. Use a [separate Winix account](#getting-started). If you already do, remove and re-add the integration to force a fresh login.

</details>

<details>
<summary><b>A purifier shows as unavailable</b></summary>

Winix reports it isn't connected. Its **Connection** sensor says which kind: **Wi-Fi turned off** means the purifier closed the connection itself, which is what its Wi-Fi button does, so press that button again. **Connection lost** means it went silent, usually because it's unplugged or the network dropped.

</details>

<details>
<summary><b>Changes take a while to show up</b></summary>

Check a purifier's **Status updates** sensor. **Live** means changes arrive within a second or two. **Polling** means the live connection to Winix is down, so purifiers are checked on the polling interval until it returns. The log says when it switches either way.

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
