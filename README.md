# Home update checker

Keeps track of which devices at home need software or firmware updates.

Each device checks itself once a day and **pushes** a small JSON report to a
receiver on the Raspberry Pi. The reports are shown in
[NetAlertX](https://github.com/netalertx/NetAlertX) by the `update_checker`
plugin, next to the devices NetAlertX finds on the network, and NetAlertX sends
a notification when a device's update status changes. Without NetAlertX,
`tools/update_summary.py` prints the same information and can send an ntfy push.

```
 Windows PC ──(daily scheduled task)──┐
 Windows PC ──(daily scheduled task)──┤  HTTP POST + token
                                      ▼
                      Raspberry Pi: receiver.py ──► /var/lib/update-checker/reports/*.json
 Raspberry Pi ──(daily systemd timer)───────────────────────────▲            │
                                                                            ▼
                                       NetAlertX plugin "update_checker"  or  tools/update_summary.py
```

| Device | What is checked | How |
|---|---|---|
| Raspberry Pi | apt packages (security updates flagged), bootloader/USB firmware, pending reboot | `collectors/raspberrypi/collect.py`, systemd timer |
| Windows PCs | Windows Update (incl. drivers and Defender definitions), winget apps, pending reboot | `collectors/windows/Collect-Updates.ps1`, scheduled task |

Planned next: OpenWrt router, Android phones, Chromecast, Nintendo Switch 2.

Status values shown per device: `up-to-date`, `updates`, `security-updates`,
`reboot-needed`, `stale` (no report for 48 hours) and `error`.

## 1. Set up the Raspberry Pi

Needs Raspberry Pi OS (Debian) with Python 3.9 or newer and systemd. Nothing else to install.

```bash
sudo git clone https://github.com/cliveontoast/netalertx /opt/update-checker

# Create the shared token the devices use to send reports
sudo mkdir -p /etc/update-checker
python3 -c "import secrets; print(secrets.token_urlsafe(32))" | sudo tee /etc/update-checker/token
sudo chmod 600 /etc/update-checker/token

# Receiver (port 8765) and the Pi's own daily check (06:50)
sudo cp /opt/update-checker/receiver/systemd/* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now update-receiver.service update-collector.timer
sudo systemctl start update-collector.service     # run the Pi check once now

python3 /opt/update-checker/tools/update_summary.py --reports-dir /var/lib/update-checker/reports
```

Check the receiver is reachable from another machine: `http://<pi-address>:8765/healthz` should answer `ok`.
Give the Pi a fixed address (a DHCP reservation on the router) so the PCs can always find it.

## 2. Set up each Windows PC

Copy the `collectors\windows` folder to the PC (or clone the repository), then in PowerShell
**as your normal user** (not as administrator):

```powershell
cd path\to\collectors\windows
powershell -ExecutionPolicy Bypass -File .\Install-UpdateTask.ps1 `
    -ReceiverUrl http://<pi-address>:8765 -Token <token from /etc/update-checker/token>
```

This creates a scheduled task "Update Checker" that runs daily at 07:00 and at logon (it catches
up if the PC was off), and runs the first check straight away. Add `-At 19:30` to pick another
time, or `-InstallWingetModule` to install Microsoft's `Microsoft.WinGet.Client` module, which
reads winget more reliably than the command-line output. `-Uninstall` removes everything.

To try the check without sending anything: `.\Collect-Updates.ps1 -NoPush`.

## 3. Show it in NetAlertX (optional)

NetAlertX publishes images for `arm64`, `arm/v7` and `arm/v6`, so it runs on a Pi. Add two
read-only mounts to its `docker-compose.yml`:

```yaml
services:
  netalertx:
    image: ghcr.io/netalertx/netalertx:latest
    network_mode: host
    # ... the rest of the upstream compose file ...
    volumes:
      - netalertx_data:/data
      - /etc/localtime:/etc/localtime:ro
      - /opt/update-checker/update_checker:/app/server/plugins/update_checker:ro
      - /var/lib/update-checker/reports:/update-reports:ro
```

Then in NetAlertX: **Settings → Core → Loaded plugins**, add **Device updates (UPDCHK)**, save, and
reload. The plugin reads the reports every hour by default (`UPDCHK_RUN_SCHD`). Each row links to
the NetAlertX device with the same MAC address, and appears on that device's page. Notifications
use whatever publishers you have set up in NetAlertX (ntfy, Telegram, email, Apprise, ...); by
default you are notified when a device is first seen and when its update status changes.

## Without NetAlertX

```bash
python3 tools/update_summary.py --reports-dir /var/lib/update-checker/reports
python3 tools/update_summary.py --ntfy-url https://ntfy.sh/<your-secret-topic>   # push when something needs attention
```

It exits with status 1 when any device needs attention, so it can also be used from cron.

## Security notes

* Reports travel over plain HTTP on your home network with a shared token. They contain device
  names, versions and MAC addresses, nothing secret. For HTTPS, give the receiver
  `--tls-cert`/`--tls-key`.
* The receiver accepts only `POST /reports/<name>` with the right token, checks each report's
  shape, caps the size at 2 MB and writes only inside its reports folder.
* On Windows the token is saved in `%LOCALAPPDATA%\UpdateChecker\config.json`, readable only by your user.

## Development

```bash
python3 -m pytest -q                       # Python tests; also runs the PowerShell checks if pwsh is installed
pwsh -NoProfile -File tests/windows/Collect-Updates.Tests.ps1
```

The report format is described in [docs/report-format.md](docs/report-format.md).
