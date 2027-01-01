# Home update checker

This tool keeps track of which devices at home need software or firmware updates.

Every day, each device checks itself and sends a small report to a Raspberry Pi on your network.
You see the results in one place: a table on the Pi, or a dashboard in
[NetAlertX](https://github.com/netalertx/NetAlertX) that also notifies you when a device needs updating.

| Device | What is checked |
|---|---|
| Raspberry Pi (or any Debian/Ubuntu machine) | apt packages (security updates flagged), Pi bootloader and USB firmware, pending reboot |
| Windows 10/11 PCs | Windows Update (including drivers and Defender definitions), apps that winget can update, pending reboot |
| OpenWrt routers | New stable OpenWrt releases (always flagged as security updates), and whether one is published for your router model; optionally packages |

Planned next: Android phones.

```
 Windows PC ──(daily scheduled task)──┐
 Windows PC ──(daily scheduled task)──┤   report sent over your home network
 OpenWrt router ──(daily cron job)────┤
                                      ▼
                     Raspberry Pi: receiver ──► /var/lib/update-checker/reports/*.json
 Raspberry Pi ──(daily timer)──────────────────────────▲                │
                                                                        ▼
                                 NetAlertX dashboard + notifications   or   summary table / ntfy push
```

Each device ends up with one of these statuses:

| Status | Meaning |
|---|---|
| `up-to-date` | Nothing to install |
| `updates` | Updates are waiting |
| `security-updates` | At least one waiting update is a security fix |
| `reboot-needed` | Updates are installed but the device needs a restart |
| `stale` | No report for 48 hours (device off, or its daily check stopped) |
| `error` | The check failed; the details say why |

---

## What you need

* A **Raspberry Pi** that stays on, running Raspberry Pi OS Bookworm (64-bit is best). Any always-on
  Debian or Ubuntu machine also works. The receiver needs Python 3.9 or newer, which these already have.
* Your **Windows PCs**, signed in with your normal user account.
* *Optional:* an **OpenWrt router** (Part 3). Tested with OpenWrt 25.12.
* *Optional:* **Docker** on the Pi, if you want the NetAlertX dashboard (Part 4).

To see what your Pi has, run this on it:

```bash
cat /proc/device-tree/model; echo; grep PRETTY /etc/os-release; uname -rm; python3 --version; git --version; docker --version
```

"command not found" for `git` or `docker` just means it isn't installed yet. The steps below say when you need it.

---

## Part 1: Set up the Raspberry Pi

Run these commands on the Pi, either in a terminal on the Pi or over SSH.

**1. Install git** (skip this if `git --version` worked above):

```bash
sudo apt update && sudo apt install -y git
```

**2. Download this project** to `/opt/update-checker`:

```bash
sudo git clone https://github.com/cliveontoast/netalertx /opt/update-checker
```

**3. Create a token.** This is a password that your devices use to send reports. Only devices that
know the token can send one.

```bash
sudo mkdir -p /etc/update-checker
python3 -c "import secrets; print(secrets.token_urlsafe(32))" | sudo tee /etc/update-checker/token
sudo chmod 600 /etc/update-checker/token
```

The token is printed on screen. You'll need it for each PC in Part 2. To see it again later, run `sudo cat /etc/update-checker/token`.

**4. Start the receiver and the Pi's own daily check.** The receiver listens on port 8765, and the
Pi checks itself every day at 06:50.

```bash
sudo cp /opt/update-checker/receiver/systemd/* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now update-receiver.service update-collector.timer
sudo systemctl start update-collector.service
```

The last command runs the Pi's check once now. It refreshes the package lists, so it can take a minute.

**5. Check it worked:**

```bash
sudo python3 /opt/update-checker/tools/update_summary.py --reports-dir /var/lib/update-checker/reports
```

You should see a table with one row for the Pi.

**6. Note the Pi's address**, which you'll need for each PC:

```bash
hostname -I
```

Use the first address shown, for example `192.168.1.50`. On any PC, open
`http://192.168.1.50:8765/healthz` in a browser (with your address). It should show `ok`.

> **Tip:** Give the Pi a fixed address so the PCs can always find it. Do this on your router as
> a *DHCP reservation* or *static lease*. On OpenWrt it's under **Network → DHCP and DNS → Static Leases**.

---

## Part 2: Set up each Windows PC

Repeat these steps on every PC.

**1. Download this project.** On the [project page](https://github.com/cliveontoast/netalertx),
click the green **Code** button, then **Download ZIP**. Extract the ZIP, for example to your Downloads folder.

**2. Open PowerShell** as your normal user. **Don't** use "Run as administrator". Press Start,
type `PowerShell` and press Enter. Then go to the Windows folder inside the extracted project:

```powershell
cd "$env:USERPROFILE\Downloads\netalertx-main\collectors\windows"
```

**3. Run the installer.** Replace the address with your Pi's address from Part 1, step 6, and the
token with the one from Part 1, step 3:

```powershell
powershell -ExecutionPolicy Bypass -File .\Install-UpdateTask.ps1 -ReceiverUrl http://192.168.1.50:8765 -Token "paste-the-token-here"
```

The installer:

* saves the Pi's address and the token in `%LOCALAPPDATA%\UpdateChecker`, readable only by you
* creates a scheduled task called **Update Checker**. It runs every day at 07:00 and when you sign in,
  and catches up if the PC was off at 07:00. It runs as you, not as an administrator, because
  winget only works in a user session.
* runs the first check straight away. Windows Update can take a few minutes, and at the end it prints
  `Sent report for <PC name> (N pending updates)`.

**4. Check it arrived.** On the Pi, run the summary from Part 1, step 5 again. The PC now has its own row.

Options for the installer:

| Option | What it does |
|---|---|
| `-At 19:30` | Run the daily check at a different time |
| `-InstallWingetModule` | Install Microsoft's `Microsoft.WinGet.Client` module, which reads winget more reliably than its text output |
| `-Uninstall` | Remove the scheduled task and saved settings |

To try the check without sending anything, run `.\Collect-Updates.ps1 -NoPush`. It prints the report instead.

---

## Part 3 (optional): Set up an OpenWrt router

This only checks for updates. It never installs or changes firmware. It uses tools that come with
OpenWrt, so it doesn't install any packages.

**1. Connect to the router over SSH**, from a terminal or PowerShell. Use your router's address:

```bash
ssh root@192.168.1.1
```

**2. Run the installer.** Replace the address with your Pi's address from Part 1, step 6, and the
token with the one from Part 1, step 3:

```sh
wget -O /tmp/update-checker.sh https://raw.githubusercontent.com/cliveontoast/netalertx/main/collectors/openwrt/update-checker.sh
sh /tmp/update-checker.sh install http://192.168.1.50:8765 paste-the-token-here
```

It installs `/usr/bin/update-checker`, saves the settings in `/etc/update-checker.conf`, adds a
daily job at 06:40 router time, and runs the first check. It ends with `Sent report for <router name>`.
The check and its settings are added to the files OpenWrt keeps through a firmware upgrade.

**3. Check it arrived.** On the Pi, run the summary from Part 1, step 5 again. The router now has its own row.

Useful commands on the router:

| Command | What it does |
|---|---|
| `update-checker` | Check now and send the report |
| `update-checker --print` | Check now and print the report without sending it |
| `update-checker uninstall` | Remove the check, its settings and the daily job |

Every new OpenWrt release is marked as a security update. Stable releases regularly include security
fixes, and OpenWrt's release list doesn't say which ones do, so the release notes have the details.

When a new release shows up, read its release notes and back up your settings
(**System → Backup / Flash Firmware**) before upgrading. OpenWrt 25.12 includes `owut` on most routers:
`owut check` shows what would change, and `owut upgrade` installs it and keeps your settings and packages.

Package updates aren't listed by default, because OpenWrt advises against upgrading packages one by
one, and a new firmware image brings newer packages anyway. To list them too, set
`CHECK_PACKAGES=1` in `/etc/update-checker.conf`.

### Optional extra: restart the WAN when it has no IPv4 address

This has nothing to do with update checks, and you only need it if you have this problem: after a
restart or a dropout, the router has no IPv4 internet until you press **Restart** (or **Stop** and
**Reset**) on the WAN interface. It can happen on PPPoE connections when the provider ends the IPv4
half of the connection while the IPv6 half stays up, because OpenWrt then doesn't retry by itself.

The watchdog checks once a minute. After about 3 minutes without an IPv4 address it restarts the
interface, then waits longer between tries (5, 10, 20, then every 30 minutes) if that didn't help. It
does nothing if you stopped the interface yourself or the cable is unplugged. Don't use it on an
IPv6-only connection, because it would keep restarting it.

On the router:

```sh
wget -O /tmp/wan-watchdog.sh https://raw.githubusercontent.com/cliveontoast/netalertx/main/extras/openwrt/wan-watchdog.sh
sh /tmp/wan-watchdog.sh install
```

It ends with `Installed and running`, starts at every boot, and is kept through firmware upgrades. If your
internet interface isn't called `wan`, add its name after `install`. To see what it did, run
`logread -e wan-watchdog`. To remove it, run `wan-watchdog uninstall`.

---

## Part 4 (optional): Dashboard and notifications with NetAlertX

[NetAlertX](https://github.com/netalertx/NetAlertX) scans your network for devices and can send
notifications through ntfy, Telegram, email, Pushover and many other services. This project adds a
**Device updates** plugin to it. Each device's update status appears in a table and on that
device's page, matched by MAC address. NetAlertX publishes images for 64-bit and 32-bit Raspberry Pi
OS, so it runs on a Pi 3, 4 or 5.

**1. Install Docker** if `docker --version` didn't work, using Docker's official install script:

```bash
curl -fsSL https://get.docker.com | sudo sh
```

**2. Apply two network settings** that NetAlertX recommends for scanning. They are set on the Pi
itself because recent Docker versions refuse to set them from the compose file:

```bash
printf 'net.ipv4.conf.all.arp_ignore=1\nnet.ipv4.conf.all.arp_announce=2\n' | sudo tee /etc/sysctl.d/99-netalertx.conf
sudo sysctl --system
```

**3. Start NetAlertX.** The compose file in [`netalertx/docker-compose.yml`](netalertx/docker-compose.yml)
is NetAlertX's standard setup plus the plugin and the reports folder:

```bash
cd /opt/update-checker/netalertx
sudo docker compose up -d
```

The first start downloads the image, which takes a few minutes. The web interface uses port
20211. If something else on your Pi already uses that port, change `PORT` in the compose file first.

On a Raspberry Pi you may see `Your kernel does not support memory limit capabilities or the cgroup is
not mounted. Limitation discarded.` This is only a warning, and NetAlertX still starts. Raspberry Pi OS
turns off memory limits by default, so the 1 GB cap in the compose file isn't applied.

Run the first command too: `docker compose` only finds the compose file from inside that folder.

You only need to do this once. After that, NetAlertX starts by itself whenever the Pi boots, as long
as Docker does. To check that, run `systemctl is-enabled docker`. If it doesn't say `enabled`, run
`sudo systemctl enable docker`. If you stop NetAlertX yourself with `docker stop`, it stays off until you
start it again with `sudo docker start netalertx`.

**4. Open NetAlertX** at `http://<pi-address>:20211`, for example `http://192.168.1.50:20211`.

**5. Turn on the plugin.** Go to **Settings → Core → Loaded plugins**, add **Device updates (UPDCHK)**,
click **Save**, then reload the page.

**6. See the results.** In the left-hand menu, go to **Integrations → Plugins**, then pick
**Device updates**. The plugin reads the reports at 15 minutes
past every hour, so the first rows can take up to an hour to appear. Rows whose MAC address matches
a device NetAlertX has found also appear on that device's page.

**7. Get notifications.** Set up a notification service in NetAlertX. For example, for
[ntfy](https://ntfy.sh): add **NTFY** to **Loaded plugins**, save, then under **Settings → NTFY**
set *When to run* to `on_notification` and choose a hard-to-guess topic name. Install the ntfy app
on your phone and subscribe to the same topic. By default you're notified when a device first
reports and whenever its update status changes. You can change this in **Settings → Device updates**
(*Watched* and *Report on*).

---

## Without NetAlertX

The summary script works on its own:

```bash
# Table of all devices
sudo python3 /opt/update-checker/tools/update_summary.py --reports-dir /var/lib/update-checker/reports

# The same, plus an ntfy push to your phone when anything needs attention
sudo python3 /opt/update-checker/tools/update_summary.py --reports-dir /var/lib/update-checker/reports \
    --ntfy-url https://ntfy.sh/your-hard-to-guess-topic
```

The reports can only be read by root, so these commands need `sudo`.

To get that push every morning, run `sudo crontab -e` on the Pi and add:

```
30 7 * * * python3 /opt/update-checker/tools/update_summary.py --reports-dir /var/lib/update-checker/reports --ntfy-url https://ntfy.sh/your-hard-to-guess-topic > /dev/null
```

---

## Updating to a newer version

On the Pi:

```bash
cd /opt/update-checker && sudo git pull
sudo cp receiver/systemd/* /etc/systemd/system/ && sudo systemctl daemon-reload
sudo systemctl restart update-receiver.service
sudo docker restart netalertx    # only if you use NetAlertX
```

On each PC, download the ZIP again and re-run the installer from Part 2, step 3. Update the Pi first: the router
check needs a receiver from the same version or newer.

On an OpenWrt router (this keeps your settings and sends a new report):

```sh
wget -O /tmp/update-checker.sh https://raw.githubusercontent.com/cliveontoast/netalertx/main/collectors/openwrt/update-checker.sh &&
  cp /tmp/update-checker.sh /usr/bin/update-checker &&
  chmod 755 /usr/bin/update-checker && update-checker
```

---

## Troubleshooting

| Problem | What to check |
|---|---|
| PC says it can't connect | Open `http://<pi-address>:8765/healthz` in the PC's browser. If it doesn't show `ok`, check the Pi's address (it may have changed; see the tip in Part 1) and run `sudo systemctl status update-receiver` on the Pi. |
| PC gets `401` | The token doesn't match. Run `sudo cat /etc/update-checker/token` on the Pi and re-run the installer on the PC with that token. |
| A PC shows `stale` | The PC was off or the task didn't run. Open **Task Scheduler**, find **Update Checker** and look at its last run result, or run it now: `Start-ScheduledTask "Update Checker"`. |
| The Pi shows `stale` | Run `systemctl list-timers update-collector.timer` and `journalctl -u update-collector`. |
| A device shows `error` | The details column says which check failed and why. |
| The router says it couldn't send the report | Check the Pi's address and the token, and that the Pi has the latest version (see [Updating](#updating-to-a-newer-version)). An older receiver answers `411` in its log. |
| The router shows `stale` | Run `logread -e update-checker` on the router to see the last daily run, or `update-checker` to run it now. |
| Receiver logs | `journalctl -u update-receiver -f` |
| `docker compose` says `no configuration file provided: not found` | You're in the wrong folder. Run `cd /opt/update-checker/netalertx` first. |
| NetAlertX doesn't open on port 20211, but `http://<pi-address>:8765/healthz` shows `ok` | The Pi is reachable but NetAlertX isn't running, or is still starting. Run `sudo docker ps -a`. If `netalertx` isn't listed, do Part 4, step 3. If it's listed but not `Up`, run `sudo docker logs --tail 50 netalertx` to see why. |
| NetAlertX shows no rows | Make sure **Device updates** is in **Loaded plugins**. Run `sudo docker exec netalertx ls /update-reports` to check the reports folder is mounted, and `sudo docker logs netalertx \| grep UPDCHK` to see the plugin's runs. |

---

## Uninstall

On the Pi:

```bash
sudo systemctl disable --now update-receiver.service update-collector.timer
sudo rm /etc/systemd/system/update-receiver.service /etc/systemd/system/update-collector.*
sudo systemctl daemon-reload
cd /opt/update-checker/netalertx && sudo docker compose down    # only if you use NetAlertX
sudo rm -rf /opt/update-checker /etc/update-checker /var/lib/update-checker /var/lib/private/update-checker
```

On each PC, run the installer with `-Uninstall`. On an OpenWrt router, run `update-checker uninstall`, and
`wan-watchdog uninstall` if you installed the WAN watchdog.

---

## Security notes

* Reports travel over plain HTTP on your home network, protected by the token. They contain device
  names, software versions and MAC addresses, nothing secret. For HTTPS, start the receiver with
  `--tls-cert` and `--tls-key`.
* The receiver accepts only `POST /reports/<name>` with the right token. It checks each report's
  shape, limits reports to 2 MB, and writes only inside its reports folder. It runs as an
  unprivileged systemd user with a read-only view of the rest of the system.
* Don't open port 8765 to the internet.

## How it works and adding devices

Every collector produces the same JSON report, described in [docs/report-format.md](docs/report-format.md).
To support a new kind of device, produce that report and send it to `POST /reports/<name>`.

| Folder | Contents |
|---|---|
| `collectors/raspberrypi/` | Pi / Debian check (Python, standard library only) |
| `collectors/windows/` | Windows check and scheduled-task installer (PowerShell 5.1 and 7) |
| `collectors/openwrt/` | OpenWrt check and installer in one shell script |
| `extras/openwrt/` | Optional WAN watchdog, not part of the update check |
| `receiver/` | The receiver and its systemd units |
| `update_checker/` | The NetAlertX plugin |
| `netalertx/` | Compose file for running NetAlertX with the plugin |
| `tools/` | The summary script |

## Development

```bash
python3 -m pytest -q    # also runs the PowerShell checks if pwsh is installed
pwsh -NoProfile -File tests/windows/Collect-Updates.Tests.ps1
```

## License

MIT
