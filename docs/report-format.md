# Update report format (schema version 1)

Every collector produces one JSON object per device and sends it with

```
POST /reports/<name>
Authorization: Bearer <token>
Content-Type: application/json
```

`<name>` is 1–64 characters from `A-Z a-z 0-9 . _ -` (usually the hostname). The receiver saves it
as `<name>.json`, replacing the previous report for that device.

```json
{
  "schema_version": 1,
  "collector_version": "0.1.0",
  "hostname": "OFFICE-PC",
  "device_type": "windows",
  "model": null,
  "collected_at": "2026-12-23T07:00:12+08:00",
  "os": { "name": "Microsoft Windows 11 Pro", "version": "24H2", "build": "26100.2605" },
  "network": { "macs": ["aa:bb:cc:dd:ee:ff"], "ips": ["192.168.1.20"] },
  "reboot_required": false,
  "updates": [
    {
      "source": "windows_update",
      "name": "2026-12 Cumulative Update for Windows 11 Version 24H2 (KB5050000)",
      "installed": null,
      "available": "KB5050000",
      "security": true,
      "detail": "Security Updates; Severity: Critical"
    },
    {
      "source": "winget",
      "name": "Mozilla Firefox (x64 en-US)",
      "installed": "132.0.2",
      "available": "133.0",
      "security": null,
      "detail": "Mozilla.Firefox"
    }
  ],
  "errors": []
}
```

| Field | Required | Notes |
|---|---|---|
| `schema_version` | yes | Always `1` for now. |
| `hostname` | yes | Shown as the device name. |
| `device_type` | yes | `windows`, `raspberrypi`, `linux`, `openwrt`; later `android`, ... |
| `collected_at` | yes | ISO 8601 with time zone. Reports older than 48 hours are shown as `stale`. |
| `updates` | yes | List, empty when up to date. Each entry needs `name`. |
| `updates[].source` | | `apt`, `eeprom`, `windows_update`, `winget`, `openwrt`, `package`, ... |
| `updates[].security` | | `true`, `false`, or `null` when unknown. |
| `network.macs` | | The first MAC links the report to the NetAlertX device. |
| `reboot_required` | | `true` when installed updates wait for a restart. |
| `errors` | | `{source, message}` for checks that failed. A report with errors and no updates is shown as `error`. |

The body can be sent with `Content-Length` or with chunked transfer encoding.

New collectors (phones, ...) only need to produce this shape and POST it.
