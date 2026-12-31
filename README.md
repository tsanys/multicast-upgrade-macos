# multicast-upgrade-macos

Native macOS/Unix implementation of the ONU multicast firmware upgrade tool.
It covers two wire protocols in one app:

- **Gala v1.3** — UDP multicast (`225.0.0.0:9999`, 1062-byte frames), reverse
  engineered from `MulticastUpgradeTool.exe` v1.3 (the newer Windows tool).
- **Legacy 0x88BE** — raw Ethernet (EtherType `0x88be`) discovery, firmware
  upgrade and factory reset, implemented with [Scapy](https://scapy.net/) over
  BPF/libpcap.

The desktop app is a native SwiftUI front-end in the Liquid Glass style
(macOS 26+) backed by a bundled Python protocol engine over JSON-lines IPC. A
Tkinter GUI remains available from a source checkout via the legacy `gui`
subcommand, and every protocol feature is scriptable from the CLI.

## Features

- Native SwiftUI macOS app (`.app` bundle and drag-to-install DMG) with
  Liquid Glass cards, sidebar navigation, file pickers, live counters and an
  activity log:
  - **Gala v1.3** page — adapter/IP picker, BootBase and ImageBin file selection,
    TX packets / data / wire / completed-pass counters, start/stop.
  - **Legacy 0x88BE** page — interface binding, upgrade/reset mode toggles,
    package inspector, live device table, progress and logs.
- Gala v1.3 sender: 1062-byte UDP frames (`gala` magic, folded 16-bit checksum,
  per-file sequence reset, BootBase `0x100` / ImageBin `0x200` / optional
  `0x400` file cycling, 1024-byte payload chunks) multicast to
  `225.0.0.0:9999` with TTL 2.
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

- macOS 26 or newer for the native SwiftUI app (Apple Silicon or Intel), or
  macOS 12+ / Linux for the CLI. Building the UI requires Xcode (Swift 6.4+).
- Python 3.9+ and Scapy for the CLI and backend (bundled inside the app).
- For **Gala v1.3**: any active interface with an IPv4 address (wired
  preferred; Wi-Fi works as a multicast source when the network routes
  multicast). macOS may ask for Local Network permission on first start.
- For **Legacy 0x88BE**: a **wired Ethernet** interface. Wi-Fi adapters do not
  carry custom EtherType `0x88be` frames; use a built-in Ethernet port, a
  USB-C/USB Ethernet adapter, or a Thunderbolt Ethernet adapter.
- Raw packet access for legacy mode, which on macOS requires `sudo` (or BPF
  device access, for example Wireshark's ChmodBPF + membership in the
  `access_bpf` group).
- The optional Tkinter GUI for source checkouts needs a Python build with Tk
  support (e.g. `brew install python-tk@3.13`).

## Install

### macOS app (DMG)

Download `Multicast-Upgrade-Tool-<version>-<arch>.dmg` from the Releases page,
open it, and drag **Multicast Upgrade Tool** into **Applications**. The app
bundle contains the SwiftUI front-end and the bundled Python protocol engine
(`Contents/Resources/backend`). The same Python package also provides the CLI.

The DMG is built locally (ad-hoc signed, not notarized). If macOS quarantines
a downloaded copy, right-click the app and choose **Open**, or run:

```sh
xattr -dr com.apple.quarantine "/Applications/Multicast Upgrade Tool.app"
```

To build and install the app from a source checkout:

```sh
./scripts/build_dmg.sh 0.4.2 --install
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

### Desktop GUI (native SwiftUI app)

Launch the installed app from Applications or with:

```sh
open -a "Multicast Upgrade Tool"
```

The sidebar switches between **Gala v1.3** (⌘1) and **Legacy 0x88BE** (⌘2).
**Tools → Refresh Interfaces** (⇧⌘R) rescans adapters, **About** shows protocol
and backend versions, and the footer indicator reports whether the bundled
backend is ready. The app asks for Local Network permission the first time it
starts; allow it so multicast and raw Ethernet frames can be sent.

#### Gala v1.3 page

1. Pick a network interface under **Network Interface** (adapters with an IPv4
   address are listed; wired adapters are preferred). Refresh with the button
   if you plug in a dock.
2. Choose a **BootBase File** (`0x100`) and/or an **ImageBin / RAS File**
   (`0x200`). Sizes are shown next to each selection and can be cleared.
3. Click **Start**. Packets are sent every 20 ms (≈50 datagrams/s, matching
   the original's observed field pacing) in the original tool's order:
   BootBase chunks → ImageBin chunks → repeat, with the sequence number
   resetting to 0 after each file pass. For the **AR (auto-reset)** image
   workflow, leave BootBase empty and select the image only as
   **ImageBin / RAS File**.
4. Watch **TX Packets**, **Data**, **Wire** and **Files Done** counters plus
   the current file/type/sequence line. Click **Stop** to end transmission.
   If the LAN link or interface IPv4 address briefly disappears — even right
   when you click **Start** — the status changes to **Waiting for link** and the
   sender retries every 0.25 s without skipping a chunk or resetting the
   sequence until the interface returns. If DHCP assigns a different address
   after a flap, the sender rebinds its socket to the new IPv4 automatically.

The original tool sends to `225.0.0.0:9999` and binds the selected adapter's
IPv4 on source port 999 with `IP_MULTICAST_TTL=2`. macOS denies binding a
specific unicast IP on a privileged port without root, so the sender next
tries the wildcard address `0.0.0.0:999` while `IP_MULTICAST_IF` pins the
selected adapter — this keeps the wire source port at **999** with the selected
adapter's IPv4, matching the Windows tool. Only if that also fails does it use
an ephemeral source port.

#### Legacy 0x88BE page

1. Select a wired Ethernet interface and click **Bind Interface**. ONUs that
   answer status queries appear in the **Discovered ONUs** table.
2. Click **Choose Package…** to load a firmware package. The package card shows
   name, MD5, size, type, version, CRC32 and total pieces (1024-byte chunks).
3. Toggle **Upgrade Firmware** and/or **Reset to Factory** (before binding),
   then click **Start**.
   - Upgrade only: packet type `0x04`
   - Reset only: packet type `0x10`
   - Both: restore defaults then upgrade, packet type `0x14`
4. Watch per-device status, progress, received blocks and the activity log.
   Click **Stop** when finished; discovery continues so you can start again or
   bind another interface. **Unbind** releases the BPF socket.

Like the original Windows tool, legacy mode keeps retransmitting until you
click **Stop**. It refuses to start without a bound interface, a selected
operation, and (for upgrade) a package file.

#### Gala v1.3 from the command line

```sh
multicast-upgrade gala -i en0 --bootbase boot.bin --imagebin image.bin
multicast-upgrade gala --local-ip 192.168.1.20 --bootbase boot.bin --duration 30
multicast-upgrade gala -i en0 --bootbase boot.bin --imagebin image.bin --max-packets 500
```

Options:

- `-i, --interface NAME` — pick the adapter whose IPv4 address is used, or
- `--local-ip IP` — bind an explicit local IPv4 address.
- `--bootbase FILE`, `--imagebin FILE`, `--extra FILE` — file slots for types
  `0x100`, `0x200` and `0x400` (at least one required).
- `--interval SECONDS` — delay between datagrams (default `0.020`; ≈50
  datagrams/s, matching the ≈20 min / 61k packets observed with the Windows
  tool's `Sleep(12)` under its 15.6 ms timer granularity).
- `--duration SECONDS` — stop after this many seconds (`0` = until Ctrl-C).
- `--max-packets N` — stop after N datagrams (`0` = unlimited).
- `--log FILE`, `-v` — write debug logs / show them on stderr.
- `serve` — internal JSON-lines IPC backend used by the SwiftUI app.

### Legacy Tkinter GUI (source checkouts)

The original lightweight Tkinter GUI is still available from a source checkout
when your Python has Tk support:

```sh
.venv/bin/multicast-upgrade          # launches the Tkinter GUI
# or explicitly
.venv/bin/multicast-upgrade gui
```

It exposes the same legacy 0x88BE workflow: bind a wired interface, browse a
firmware package, choose Upgrade and/or Reset to Factory, Start/Stop, and watch
the device table, statistics and log.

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

### Gala v1.3

Gala uses UDP multicast to `225.0.0.0:9999` from a socket bound to the selected
adapter's IPv4 address (requested source port 999, `IP_MULTICAST_TTL=2`). Frames
are 1062 bytes (`0x426`), all integers big-endian:

| Offset | Size | Field |
| --- | --- | --- |
| `0x00` | 4 | magic `"gala"` |
| `0x04` | 2 | folded 16-bit checksum over the actual payload bytes (`(sum & 0xffff) + (sum >> 16)`) |
| `0x06` | 4 | sequence number per file (starts at 0, resets after each file pass) |
| `0x0a` | 4 | payload length actually sent (1..1024) |
| `0x0e` | 4 | full file length |
| `0x12` | 4 | file type + active mask: `0x101` BootBase only, `0x202` ImageBin only, `0x203` both |
| `0x16` | 16 | reserved zero bytes |
| `0x26` | 1024 | payload chunk (zero-padded after the final short chunk) |

Files are sent in cycles at 20 ms per datagram (≈50 packets/s). A short chunk
ends a file pass;
the sender switches to the next selected file and resets the sequence to 0.
Single-file selections still cycle that file and reset the sequence each pass.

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

Run the JSON-lines IPC backend directly (used by the SwiftUI app):

```sh
.venv/bin/python -m multicast_upgrade.cli serve
# or the bundled copy inside the app:
"/Applications/Multicast Upgrade Tool.app/Contents/Resources/backend/multicast-upgrade-backend" serve
```

Build the macOS `.app` bundle and DMG:

```sh
./scripts/build_dmg.sh 0.4.2            # builds release/Multicast-Upgrade-Tool-0.4.2-<arch>.dmg
./scripts/build_dmg.sh 0.4.2 --install  # also installs to /Applications
```

Useful environment overrides: `PYTHON`, `SWIFTC`, `ARCH`, `MIN_MACOS`
(default `26.0`). The backend is built with PyInstaller (`--onedir`), copied
to `Contents/Resources/backend`, and the SwiftUI binary is compiled from
`macapp/*.swift` with `swiftc` for the selected architecture.

### Releasing

Releases are built locally (no CI) and uploaded with the GitHub CLI. The
script runs the tests, builds a single-file executable for the current
architecture, writes a SHA-256 checksum, and creates or updates the GitHub
Release for the given version:

```sh
./scripts/release.sh 0.4.2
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
- **Wi-Fi selected (legacy 0x88BE)** — the CLI prints a warning; custom
  EtherType frames are not delivered over Wi-Fi. Use a wired adapter.
- **Gala reports `[Errno 65] No route to host`** — macOS local network
  privacy blocked the app, or the selected adapter has no multicast route.
  Allow Local Network access for **Multicast Upgrade Tool** in System Settings
  → Privacy & Security → Local Network, and confirm `route -n get 225.0.0.0`
  resolves through the chosen adapter. The CLI run from Terminal uses
  Terminal's existing permission.
- **Gala reports `[Errno 49] Can't assign requested address` or the LAN link
  flaps** — the selected interface lost its IPv4 address or carrier. Start no
  longer fails with `Errno 49`: when the adapter has no IPv4 yet, the sender
  enters **Waiting for link**, refreshes the address, and binds the socket as
  soon as the link returns. During a flap it pauses and retries every 0.25 s,
  resuming the exact same chunk without resetting the sequence; if DHCP assigns
  a new IPv4 it rebinds automatically (the original Windows tool also rewinds
  and retries on `SendTo` failure, keeping its already-open socket alive). If
  it happens repeatedly, check the USB Ethernet adapter, cable, and ONU power;
  on this test Mac the USB LAN link cycled roughly every 8 s while the ONU was
  in its hung state.
- **Gala source port 999** — macOS refuses `selected-IP:999` without root, so
  the sender binds `0.0.0.0:999` and uses `IP_MULTICAST_IF` to keep the selected
  adapter as the source IP; the UDP source port remains 999 like the Windows
  tool. If even the wildcard bind is unavailable, it falls back to an ephemeral
  source port.
- **`02:00:00:00:00:00` MAC** — this is why the tool enumerates MAC addresses
  via `networksetup` on macOS instead of relying on `ifconfig`/Scapy.

## License

MIT — see [LICENSE](LICENSE).
