# Reporting a bug

Check [Troubleshooting](https://github.com/regaw-leinad/homeassistant-winix-purifiers#troubleshooting) first. If that doesn't cover it, [open a bug report](https://github.com/regaw-leinad/homeassistant-winix-purifiers/issues/new?template=bug-report.yml). For questions, use [Discussions](https://github.com/regaw-leinad/homeassistant-winix-purifiers/discussions).

## What a report needs

| | Where to find it |
| --- | --- |
| **What happened** | What you did, what you expected, what happened instead, and when it started |
| **Integration version** | The integration's page under **Settings > Devices & services**, or `version` in `custom_components/winix_purifiers/manifest.json` |
| **Purifier model** | The device page in Home Assistant or the Winix app, for every model affected |
| **Logs** | **Settings > System > Logs**. Copy the lines from around the problem as text |
| **Separate Winix account** | Whether Home Assistant has [its own Winix account](separate-winix-account.md) or shares the one in the Winix app |

Also useful: whether Live updates is on, and your Home Assistant version from **Settings > About**.

## Debug logs

Debug logs show what Winix answered. Open the integration under **Settings > Devices & services**, choose **Enable debug logging** from its menu, and make the problem happen again. Choosing **Disable debug logging** downloads the log.

## Before you post

Remove passwords, tokens, your email and device IDs.

## Filing from the command line or with an AI agent

Issues created with `gh issue create` or the API skip the form, so put the same things in the body under these headings, and add the `bug` label:

```markdown
### What happened

### Integration version

### Purifier model

### Logs

### Does Home Assistant use its own Winix account?
```

Paste log lines as they are. A guess at the cause is welcome, but keep it separate from the logs.
