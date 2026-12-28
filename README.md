# multicast-upgrade-macos

Native macOS/Unix desktop and command-line implementation of the ONU
multicast firmware upgrade tool (EtherType `0x88be`). It is a clean-room
reimplementation of the wire protocol used by the original Windows GUI tool,
written in Python with [Scapy](https://scapy.net/) over BPF/libpcap and Tkinter.

## Features

- Apple-like macOS desktop GUI (SF system typography, white cards on a light
  canvas, blue accent controls, native `.app` bundle and drag-to-install DMG)
  with network interface binding, upgrade package browser, package details,
  live device table, statistics, start/stop controls and log output.
- Discover ONUs on a wired Ethernet segment by sending protocol `0x01` status
  queries and parsing protocol `0x02` status replies.
- Acknowledge every status frame with protocol `0x03` unicast to the ONU.
- Stream firmware in 1024-byte chunks (protocol `0x04`) with CRC32 validation
  fields, batching, and immediate restart of the transmission pass.
- Combined restore + upgrade mode (protocol `0x14`).
- Factory-reset-only mode (protocol `0x10`, single `01 10` frame every 0.5 s).
- Live per-device status/progress output, automatic stop once every tracked
  device reports success, timeout detection, and optional run duration.
- No legacy UDP multicast socket (`239.255.255.250:8888`) is used, matching the
  data path of the original tool.

## Requirements

- macOS 12 or newer (Apple Silicon or Intel), or Linux.
- Tkinter for the GUI (bundled in the prebuilt binary; on a source checkout
  install a Python build with Tk support, e.g. `brew install python-tk@3.13`).
- A **wired Ethernet** interface. Wi-Fi adapters do not carry custom EtherType
  `0x88be` frames; use a built-in Ethernet port, a USB-C/USB Ethernet adapter,
  or a Thunderbolt Ethernet adapter.
- Raw packet access, which on macOS requires `sudo` (or BPF device access, for
  example Wireshark's ChmodBPF + membership in the `access_bpf` group).

## Install

### macOS app (DMG)

Download `Multicast-Upgrade-Tool-<version>-<arch>.dmg` from the Releases page,
open it, and drag **Multicast Upgrade Tool** into **Applications**. The app
bundle includes both the GUI and the command-line interface.

The DMG is built locally (ad-hoc signed, not notarized). If macOS quarantines
a downloaded copy, right-click the app and choose **Open**, or run:

```sh
xattr -dr com.apple.quarantine "/Applications/Multicast Upgrade Tool.app"
```

To build and install the app from a source checkout:

```sh
./scripts/build_dmg.sh 0.3.0 --install
```

The DMG and its `.sha256` checksum are written to `release/`.

### Prebuilt binary (GitHub Releases)

Download the CLI binary for your Mac (`arm64` or `x86_64`) from the Releases page,
make it executable, and verify the checksum:

```sh
chmod +x multicast-upgrade-macos-arm64
shasum -a 256 -c multicast-upgrade-macos-arm64.sha256
```

macOS Gatekeeper may quarantine binaries downloaded through a browser. Either
remove the quarantine attribute or allow the file in System Settings:

```sh
xattr -d com.apple.quarantine multicast-upgrade-macos-arm64
```

### From source

```sh
uv venv
uv pip install -e .
sudo .venv/bin/multicast-upgrade --version
```

Without `uv`:

```sh
python3 -m venv .venv
.venv/bin/pip install -e .
```

## Usage

Raw Ethernet access is required. Running the program without arguments (or
with the `gui` subcommand) opens the desktop GUI; `list`, `scan`, `upgrade`
and `reset` remain available as command-line subcommands. On systems where BPF
access is not already granted, start it with `sudo`. The packaged binary path
is used below; for a source checkout replace
`multicast-upgrade-macos-arm64` with `.venv/bin/multicast-upgrade`.

### Desktop GUI

Launch the installed app from Applications or with:

```sh
open -a "Multicast Upgrade Tool"
```

From a terminal / prebuilt CLI binary:

```sh
./multicast-upgrade-macos-arm64          # launches the GUI
# or explicitly
./multicast-upgrade-macos-arm64 gui
```

1. Select a wired Ethernet interface and click **Bind Interface**. ONUs that
   answer status queries appear in the **Device Status** table.
2. Click **Browse...** to load a firmware package. The **Package Details**
   card shows its name, MD5, size, type and total pieces (1024-byte chunks).
3. Tick **Upgrade** and/or **Reset to Factory**, then click **Start**.
   - Upgrade only: packet type `0x04`
   - Reset only: packet type `0x10`
   - Both: restore defaults then upgrade, packet type `0x14`
4. Watch per-device status, progress bar, received blocks, statistics and the
   log. Click **Stop** when finished; discovery continues so you can start
   again or bind another interface.

Like the original Windows tool, the GUI keeps retransmitting until you click
**Stop**. It refuses to start without a bound interface, a selected operation,
and (for upgrade) a package file.

### 1. List interfaces

```sh
sudo ./multicast-upgrade-macos-arm64 list
```

Example:

```text
NAME  MAC                IP           TYPE      LINK  DESCRIPTION
en0   f8:4d:89:64:4a:9c  192.168.1.4  Wi-Fi     up    Wi-Fi
en4   e6:56:3e:0e:a9:c4  -            Ethernet  down  Ethernet Adapter (en4)
en7   e6:56:3e:0e:a9:c6  -            Ethernet  down  Ethernet Adapter (en7)
```

Use `list --json` for machine-readable output. On macOS, MAC addresses are read
from `networksetup -listallhardwareports` because `ifconfig`/Scapy report
`02:00:00:00:00:00` for some interfaces on recent macOS releases.

### 2. Scan for ONUs

```sh
sudo ./multicast-upgrade-macos-arm64 scan -i en7
```

Stops with `Ctrl-C` (or set `--duration 60`). A device is shown as soon as a
status frame arrives; its status and block count update live.

### 3. Upgrade firmware

```sh
sudo ./multicast-upgrade-macos-arm64 upgrade -i en7 -f firmware.tar.gz
```

Options:

- `--restore` — use packet type `0x14` (restore + upgrade) instead of `0x04`.
- `--duration SECONDS` — stop after this many seconds (default 300; `0` = run
  until `Ctrl-C`). Sending stops when every discovered device reports upgrade
  success unless `--no-auto-stop` is given.
- `--no-auto-stop` — behave like the original tool: keep sending the firmware
  repeatedly until stopped.
- `--device-timeout SECONDS` — mark an active device timed out after this long
  without a status frame (default 30).
- `--query-interval SECONDS` — status query interval (default 1.0).
- `--batch-size N` — frames per `sendp()` batch, 1..999 (default 20).
- `--log FILE`, `-v` — write debug logs / show them on stderr.

Example output:

```text
Interface : en7 (e6:56:3e:0e:a9:c6)
Mode      : upgrade (packet_type=0x04)
Firmware  : firmware.tar.gz  size=5123456 bytes  version=1.2.3  type=Firmware
            md5=...  crc32=0x...  chunks=5004  chunk_size=1024
Batch     : 20 frames per send call
Discovery : query every 1s, device timeout 30s, restore packet every 0.5s
Run       : duration=300s, auto-stop=on

[12:00:01] NEW      aa:bb:cc:dd:ee:ff  SN=CDATA12345678  status=Not upgraded (onu_status=0)  blocks=0/5004 (0%)
[12:00:04] STATUS   aa:bb:cc:dd:ee:ff  SN=CDATA12345678  status=Transmitting (onu_status=1)  blocks=204/5004 (4%)
...
```

### 4. Factory reset only

```sh
sudo ./multicast-upgrade-macos-arm64 reset -i en7
```

Sends the restore-only frame (`01 10`) every 0.5 s and tracks restore status
(`onu_status 5` with the restore flag maps to restore success).

## Operating notes

- Connect the Mac and the ONU(s) to the same L2 network (a switch, or directly
  with a cable). The original tool multicasts to `03:00:88:be:00:00`; ONUs
  listen for that destination MAC on their Ethernet port.
- According to the vendor user guide, the ONU must be up and the upgrade must
  be started within roughly the first 10 minutes after the ONU boots. A full
  upgrade takes about 3 minutes; the tool keeps retransmitting the image until
  the ONU reports success, so leave it running.
- Status frames from the ONU are unicast to the MAC address of the selected
  interface. The packet capture filter is
  `ether proto 0x88be and ether dst host <your MAC>`.
- The original tool picks the first network interface automatically. This CLI
  requires `-i NAME` explicitly so you can confirm it is the wired adapter.

## Status mapping

| `onu_status` | Upgrade mode (`0x04`/`0x14`) | Restore mode (`0x10`/`0x14`) |
| --- | --- | --- |
| 0 / unknown | Not upgraded | Not upgraded |
| 1 | Transmitting | Transmitting |
| 2 | Transmission failed | Transmission failed |
| 3 | Upgrading | Restoring factory |
| 4 | Upgrade failed | Restore factory failed |
| 5 | Upgrade success | Restore factory success |
| 6 | Restoring factory | Restoring factory |
| 7 | Check failed | Check failed |
| 8 | Transmission done | Transmission done |

Active statuses `1, 3, 6, 8` become **Upgrade timeout** when no status frame has
arrived for more than 30 seconds (configurable with `--device-timeout`).

## Protocol summary

All frames are Ethernet II with EtherType `0x88be`; multi-byte integers are
big-endian.

| Type | Direction | Payload |
| --- | --- | --- |
| `0x01` query | host → `03:00:88:be:00:00`, every 1 s | `01 01 <session_id:u16>` |
| `0x02` status | ONU → host MAC (unicast) | 79 bytes: `u8 version, u8 type, u16 session, 6B device MAC, char[64] SN, u8 onu_status, u32 received_blocks` |
| `0x03` check/ACK | host → ONU MAC (unicast) | `01 03 <session_id:u16>` (last query session id) |
| `0x04` upgrade / `0x14` restore+upgrade | host → multicast MAC | 28-byte header + chunk: `u8 version, u8 type, u32 file_crc, u32 file_size, u32 total_chunks, u32 offset, u32 chunk_num, u16 chunk_size, u32 chunk_crc, chunk[1024]` |
| `0x10` restore only | host → multicast MAC, every 0.5 s | `01 10` |

Session id scheme (as in the original): `((int(time.time()) & 0xff) << 8) |
((session_count + 1) & 0xff)`.

Firmware metadata shown by the CLI:

- Chunk size is 1024 bytes; `total_chunks = ceil(file_size / 1024)`.
- File CRC32 is `zlib.crc32(data) & 0xffffffff` (sent); MD5 is displayed for
  reference only and is not part of the wire protocol.
- Version is read from an entry named `fwu_ver` inside a tar archive (text before
  the first `-`), falling back to `1.0`.
- Size classification: `< 30720` bytes = Preset, `> 4096000` bytes = Firmware,
  otherwise Unknown (same thresholds as the original).

## Development

```sh
uv venv
uv pip install -e ".[dev]"
.venv/bin/pytest
```

Build the standalone executable locally:

```sh
.venv/bin/pyinstaller --noconfirm --clean --onefile \
  --name multicast-upgrade-macos-$(uname -m) \
  --paths src --collect-all scapy packaging/entrypoint.py
```

Build the macOS `.app` bundle and DMG:

```sh
./scripts/build_dmg.sh 0.3.0            # builds release/Multicast-Upgrade-Tool-0.3.0-<arch>.dmg
./scripts/build_dmg.sh 0.3.0 --install  # also installs to /Applications
```

### Releasing

Releases are built locally (no CI) and uploaded with the GitHub CLI. The
script runs the tests, builds a single-file executable for the current
architecture, writes a SHA-256 checksum, and creates or updates the GitHub
Release for the given version:

```sh
./scripts/release.sh 0.3.0
```

On an Apple Silicon Mac this produces and uploads
`multicast-upgrade-macos-arm64`; run the same script on an Intel Mac to publish
`multicast-upgrade-macos-x86_64`.

## Troubleshooting

- **`Operation not permitted` / BPF errors** — run with `sudo`, or grant BPF
  access. The CLI checks raw-socket access up front and prints the remedy.
- **No devices discovered** — confirm the interface has an active link
  (`list`), the cable is in the ONU's Ethernet port, and the ONU is powered.
  Check with `sudo tcpdump -i en7 -e ether proto 0x88be` that `0x02` frames are
  arriving at your MAC.
- **Wi-Fi selected** — the CLI prints a warning; custom EtherType frames are
  not delivered over Wi-Fi. Use a wired adapter.
- **`02:00:00:00:00:00` MAC** — this is why the tool enumerates MAC addresses
  via `networksetup` on macOS instead of relying on `ifconfig`/Scapy.

## License

MIT — see [LICENSE](LICENSE).
