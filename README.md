# Unified MAC Address Changer – Complete Code + Block-by-Block Explanation

This document contains the full unified Python script (Windows + Linux) and a detailed explanation of every major block.

---

## 1. Overview

The script provides a single tool that can change the MAC address of a network interface on both **Windows** and **Linux**.

Supported modes:

| Mode     | Meaning                                      |
|----------|----------------------------------------------|
| `find`   | Generate a random MAC (mid-range biased)     |
| `assign` | Set a specific MAC supplied by the user      |
| `reset`  | Force the MAC to `AABBCCDDEEFF`              |

Platform selection:

- Explicit: `python mac_changer.py win ...` or `python mac_changer.py lin ...`
- Automatic: omit the platform argument and the script detects the OS

It also supports a simple GUI (via `easygui`) when run with no arguments.

---

## 2. Full Script

Part removed. see the python file lol

## 3. Block-by-Block Explanation

### 3.1 Shebang, Docstring & Imports

```python
#!/usr/bin/env python3
"""
Unified MAC Address Changer – Windows & Linux
...
"""

import argparse
import platform
import subprocess
import secrets
import random
import sys
import time
import re
import os
from typing import Optional, List, Tuple
```

- `#!/usr/bin/env python3` – makes the file directly executable on Linux/macOS.
- The docstring documents the supported command-line forms.
- Standard-library imports only (plus optional `easygui`).
- `secrets` is used for cryptographically stronger randomness than `random`.
- `typing` provides type hints for clarity.

### 3.2 Optional GUI Import & Constant

```python
try:
    import easygui
    HAS_GUI = True
except ImportError:
    HAS_GUI = False

FALLBACK_MAC = "AABBCCDDEEFF"
```

- Tries to import `easygui`. If it is missing the script still works in CLI mode.
- `FALLBACK_MAC` is the hard-coded address used by the `reset` mode and as the automatic fallback when connectivity fails.

### 3.3 Common Helpers

#### `normalize_mac`

```python
def normalize_mac(mac: str) -> str:
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", mac)
    if len(cleaned) != 12:
        raise ValueError(...)
    return cleaned.upper()
```

- Strips every character that is not a hex digit (colons, dashes, spaces, etc.).
- Guarantees the result is exactly 12 uppercase hex characters.
- Raises a clear `ValueError` if the input is invalid (used by both CLI and GUI verification).

#### `generate_mac`

```python
def generate_mac(use_uaa: bool = False) -> str:
    lower = bytearray(secrets.token_bytes(5))
    lower[0] = (lower[0] & 0x0F) | (random.choice([0x70, 0x80, 0x90]) & 0xF0)

    if use_uaa:
        first = secrets.randbelow(256) & 0xFC          # UAA
    else:
        first = (secrets.randbelow(256) & 0xFC) | 0x02 # LAA

    return (bytes([first]) + bytes(lower)).hex().upper()
```

- Creates a 6-byte (48-bit) MAC.
- Forces the address into a **mid-range band** (second byte high nibble ≈ 7/8/9) so independent users are less likely to generate the same value.
- Sets or clears the U/L bit according to the `use_uaa` flag:
  - LAA (default) → second hex digit of the first byte is 2, 6, A or E.
  - UAA → second hex digit is 0, 4, 8 or C.
- Always produces a unicast address (I/G bit = 0).

#### `has_connectivity`

```python
def has_connectivity(timeout: int = 8) -> bool:
    is_windows = platform.system().lower() == "windows"
    ping_cmd = ["ping", "-n", "2", "-w", "2000"] if is_windows else ["ping", "-c", "2", "-W", "2"]
    ...
```

- Cross-platform ping test against three public DNS servers.
- Returns `True` as soon as any target replies.
- Used after a MAC change to decide whether to keep the new address or fall back to `AABBCCDDEEFF`.

### 3.4 Windows-Specific Block

#### Privilege check

```python
def windows_is_admin() -> bool:
    import ctypes
    return ctypes.windll.shell32.IsUserAnAdmin() != 0
```

- Uses the Windows API to test whether the process has elevated rights (required to write to `HKLM`).

#### Adapter enumeration

```python
def windows_list_adapters() -> List[Tuple[str, str, Optional[str]]]:
    ...
```

- Opens the network-adapter class key in the registry.
- Iterates over the numbered subkeys (`0000`, `0001`, …).
- Reads `DriverDesc` and the optional `NetworkAddress` override.
- Skips virtual / software adapters via a hard-coded skip list.
- Returns a list of `(subkey, description, current_mac)`.

#### Preferred adapter selection

```python
def windows_find_preferred() -> Optional[Tuple[str, str, Optional[str]]]:
    ...
```

- Prefers any adapter whose description contains Wi-Fi / Wireless keywords.
- Among the remaining candidates, sorts by the numeric value of the current `NetworkAddress` (smallest first). Missing overrides are treated as “largest”.

#### Setting the MAC

```python
def windows_set_mac(subkey: str, new_mac: str) -> bool:
    ...
```

- Writes the 12-character hex string into the `NetworkAddress` REG_SZ value under the chosen subkey.
- Does **not** restart the adapter (that is handled separately).

#### Restarting the adapter

```python
def windows_restart(preferred_names: List[str] = None) -> bool:
    ...
```

- Builds a list of candidate interface names (supplied name + common defaults + whatever `netsh interface show interface` reports).
- Tries `netsh ... admin=disable` followed by `admin=enable` on each name until one succeeds.

### 3.5 Linux-Specific Block

#### Privilege check

```python
def linux_is_root() -> bool:
    return os.geteuid() == 0
```

- Classic POSIX test for effective UID 0.

#### Interface enumeration

```python
def linux_list_interfaces() -> List[Tuple[str, str, Optional[str]]]:
    ...
```

- Parses `ip -o link show`.
- Detects wireless interfaces with `iw dev <name> info` (falls back to name heuristics if `iw` is missing).
- Extracts the current MAC from the `link/ether` field.
- Returns `(name, "wireless"|"other", mac)`.

#### Preferred interface

```python
def linux_find_preferred() -> Optional[Tuple[str, str, Optional[str]]]:
    ...
```

- Simply returns the first wireless interface, or the first non-loopback interface if none are wireless.

#### Setting the MAC

```python
def linux_set_mac(interface: str, new_mac: str) -> bool:
    ...
```

- Classic three-step sequence:
  1. `ip link set dev <iface> down`
  2. `ip link set dev <iface> address <mac>`
  3. `ip link set dev <iface> up`
- Converts the 12-hex-digit string into colon-separated form required by `ip`.

### 3.6 Unified High-Level Operations

These functions hide the platform differences from the rest of the program.

```python
def detect_platform() -> str: ...
def check_privileges(plat: str): ...
def find_target(plat: str): ...
def apply_mac(plat: str, target, new_mac: str) -> bool: ...
```

- `detect_platform` – returns `"win"` or `"lin"`.
- `check_privileges` – raises `PermissionError` if the required rights are missing.
- `find_target` – dispatches to the platform-specific discovery function.
- `apply_mac` – writes the new MAC **and** restarts the interface/adapter on the chosen platform.

### 3.7 GUI Block (`gui_main`)

- Checks privileges and shows an error dialog if needed.
- Presents a button box for the three modes + Quit.
- **Reset path** – confirms, calls `apply_mac` with `FALLBACK_MAC`, reports result.
- **Find path** – asks whether the user wants a UAA, generates the address, shows it.
- **Assign path** – loops until the user enters a valid MAC and confirms the cleaned version.
- After applying, waits and runs the connectivity test; falls back automatically if needed.
- All user interaction is done with `easygui` dialogs.

### 3.8 CLI Block (`cli_main`)

- Performs the same logical steps as the GUI but with print statements and `sys.exit`.
- Handles the three modes (`find` / `assign` / `reset`).
- Validates the `--mac` argument when in assign mode.
- Performs the connectivity test and optional fallback.

### 3.9 Entry Point (`main`)

```python
def main():
    raw = sys.argv[1:]

    # Detect explicit platform argument
    if raw and raw[0].lower() in ("win", "lin", "windows", "linux"):
        plat = "win" if raw[0].lower().startswith("win") else "lin"
        remaining = raw[1:]
    else:
        remaining = raw
        plat = detect_platform()

    # No remaining arguments → launch GUI
    if not remaining:
        gui_main(plat)
        return

    # Otherwise parse the mode + options and run CLI
    parser = argparse.ArgumentParser(...)
    args = parser.parse_args(remaining)
    cli_main(plat, args)
```

- Manually inspects `sys.argv` so the platform token (`win`/`lin`) can appear before the mode.
- Falls back to automatic OS detection when the platform token is omitted.
- Routes to either the GUI or the CLI path.

---

## 4. Quick Reference – Command Examples

```bash
# Windows
python mac_changer.py win find
python mac_changer.py win find --uaa
python mac_changer.py win assign --mac 11:22:33:44:55:66
python mac_changer.py win reset

# Linux
sudo python mac_changer.py lin find
sudo python mac_changer.py lin assign --mac 001A2B3C4D5E
sudo python mac_changer.py lin reset

# Auto-detect OS
python mac_changer.py find
python mac_changer.py               # opens GUI
```

---

## 5. Design Notes

- **Mid-range bias** in `generate_mac` reduces the probability that many independent users generate the identical address.
- **LAA is the default** because it is the semantically correct choice for a locally assigned address and tends to have better driver compatibility.
- **Connectivity fallback** protects against the case where a newly chosen MAC is rejected by the network (whitelist, driver restrictions, etc.).
- The script never permanently alters system configuration beyond the MAC override itself; on Linux the change is lost after a reboot unless additional NetworkManager/udev rules are added.

This single Markdown file contains both the complete working program and a thorough explanation of every major block.
```
