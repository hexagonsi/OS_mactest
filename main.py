#!/usr/bin/env python3
"""
Unified MAC Address Changer – Windows & Linux

Usage examples:
  python mac_changer.py win find
  python mac_changer.py win assign --mac 11:22:33:44:55:66
  python mac_changer.py win reset

  python mac_changer.py lin find
  python mac_changer.py lin assign --mac 11:22:33:44:55:66
  python mac_changer.py lin reset

  python mac_changer.py find          # auto-detect OS
  python mac_changer.py               # GUI (auto-detect)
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

# Optional GUI
try:
    import easygui
    HAS_GUI = True
except ImportError:
    HAS_GUI = False

FALLBACK_MAC = "AABBCCDDEEFF"

# ============================================================
# Common helpers
# ============================================================

def normalize_mac(mac: str) -> str:
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", mac)
    if len(cleaned) != 12:
        raise ValueError(
            f"MAC must be exactly 12 hex digits.\n"
            f"You entered: {mac}\nCleaned: {cleaned} ({len(cleaned)} chars)"
        )
    return cleaned.upper()


def generate_mac(use_uaa: bool = False) -> str:
    """Random unicast MAC with mid-range bias."""
    lower = bytearray(secrets.token_bytes(5))
    lower[0] = (lower[0] & 0x0F) | (random.choice([0x70, 0x80, 0x90]) & 0xF0)

    if use_uaa:
        first = secrets.randbelow(256) & 0xFC          # UAA
    else:
        first = (secrets.randbelow(256) & 0xFC) | 0x02 # LAA

    return (bytes([first]) + bytes(lower)).hex().upper()


def has_connectivity(timeout: int = 8) -> bool:
    """Cross-platform connectivity test."""
    is_windows = platform.system().lower() == "windows"
    ping_cmd = ["ping", "-n", "2", "-w", "2000"] if is_windows else ["ping", "-c", "2", "-W", "2"]

    for target in ("8.8.8.8", "1.1.1.1", "208.67.222.222"):
        try:
            result = subprocess.run(
                ping_cmd + [target],
                capture_output=True, text=True, timeout=timeout
            )
            if result.returncode == 0:
                return True
        except Exception:
            continue
    return False


# ============================================================
# Windows implementation
# ============================================================

def windows_is_admin() -> bool:
    try:
        import ctypes
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def windows_list_adapters() -> List[Tuple[str, str, Optional[str]]]:
    import winreg
    NET_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e972-e325-11ce-bfc1-08002be10318}"
    SKIP = ("virtual", "vmware", "virtualbox", "hyper-v", "bluetooth",
            "loopback", "tap-windows", "openvpn", "wintun", "wireguard", "npcap", "pseudo")
    WIFI_KW = ("wi-fi", "wifi", "wireless", "wlan", "802.11")

    adapters = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, NET_CLASS) as class_key:
            i = 0
            while True:
                try:
                    subkey = winreg.EnumKey(class_key, i)
                    i += 1
                except OSError:
                    break
                if not subkey.isdigit():
                    continue
                path = f"{NET_CLASS}\\{subkey}"
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
                        try:
                            desc, _ = winreg.QueryValueEx(key, "DriverDesc")
                        except FileNotFoundError:
                            continue
                        if any(s in desc.lower() for s in SKIP):
                            continue
                        try:
                            mac, _ = winreg.QueryValueEx(key, "NetworkAddress")
                        except FileNotFoundError:
                            mac = None
                        adapters.append((subkey, desc, mac))
                except OSError:
                    continue
    except OSError as e:
        raise RuntimeError(f"Registry error: {e}")
    return adapters


def windows_find_preferred() -> Optional[Tuple[str, str, Optional[str]]]:
    adapters = windows_list_adapters()
    if not adapters:
        return None
    wifi = [a for a in adapters if any(k in a[1].lower() for k in ("wi-fi", "wifi", "wireless", "wlan"))]
    candidates = wifi if wifi else adapters

    def key(item):
        mac = item[2]
        return (0, mac.upper()) if mac and len(mac) == 12 else (1, "FFFFFFFFFFFF")
    candidates.sort(key=key)
    return candidates[0]


def windows_set_mac(subkey: str, new_mac: str) -> bool:
    import winreg
    path = rf"SYSTEM\CurrentControlSet\Control\Class\{{4d36e972-e325-11ce-bfc1-08002be10318}}\{subkey}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "NetworkAddress", 0, winreg.REG_SZ, new_mac)
        return True
    except OSError as e:
        print(f"[!] Registry write failed: {e}")
        return False


def windows_restart(preferred_names: List[str] = None) -> bool:
    names = (preferred_names or []) + ["Wi-Fi", "WLAN", "Ethernet", "Local Area Connection"]
    # also try whatever netsh reports
    try:
        out = subprocess.check_output(["netsh", "interface", "show", "interface"], text=True)
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[0] in ("Enabled", "Disabled"):
                names.append(" ".join(parts[3:]))
    except Exception:
        pass

    seen = set()
    for name in names:
        if not name or name in seen:
            continue
        seen.add(name)
        try:
            subprocess.run(["netsh", "interface", "set", "interface", name, "admin=disable"],
                           check=True, capture_output=True, timeout=15)
            time.sleep(1.5)
            subprocess.run(["netsh", "interface", "set", "interface", name, "admin=enable"],
                           check=True, capture_output=True, timeout=15)
            return True
        except Exception:
            continue
    return False


# ============================================================
# Linux implementation
# ============================================================

def linux_is_root() -> bool:
    return os.geteuid() == 0


def linux_list_interfaces() -> List[Tuple[str, str, Optional[str]]]:
    interfaces = []
    try:
        out = subprocess.check_output(["ip", "-o", "link", "show"], text=True)
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            name = parts[1].rstrip(":")
            if name == "lo":
                continue

            is_wifi = False
            try:
                r = subprocess.run(["iw", "dev", name, "info"], capture_output=True)
                is_wifi = r.returncode == 0
            except FileNotFoundError:
                if any(x in name.lower() for x in ("wlan", "wifi", "wl", "wlp")):
                    is_wifi = True

            mac = None
            for i, p in enumerate(parts):
                if p == "link/ether" and i + 1 < len(parts):
                    mac = parts[i+1].replace(":", "").upper()
                    break
            interfaces.append((name, "wireless" if is_wifi else "other", mac))
    except Exception as e:
        print(f"[!] Failed to list interfaces: {e}")
    return interfaces


def linux_find_preferred() -> Optional[Tuple[str, str, Optional[str]]]:
    ifaces = linux_list_interfaces()
    if not ifaces:
        return None
    wifi = [i for i in ifaces if i[1] == "wireless"]
    return (wifi or ifaces)[0]


def linux_set_mac(interface: str, new_mac: str) -> bool:
    mac_colon = ":".join(new_mac[i:i+2] for i in range(0, 12, 2)).lower()
    try:
        subprocess.run(["ip", "link", "set", "dev", interface, "down"], check=True)
        time.sleep(0.4)
        subprocess.run(["ip", "link", "set", "dev", interface, "address", mac_colon], check=True)
        time.sleep(0.3)
        subprocess.run(["ip", "link", "set", "dev", interface, "up"], check=True)
        return True
    except subprocess.CalledProcessError as e:
        print(f"[!] Failed to set MAC: {e}")
        return False


# ============================================================
# Unified high-level operations
# ============================================================

def detect_platform() -> str:
    sysname = platform.system().lower()
    if sysname == "windows":
        return "win"
    if sysname == "linux":
        return "lin"
    raise RuntimeError(f"Unsupported OS: {platform.system()}")


def check_privileges(plat: str):
    if plat == "win":
        if not windows_is_admin():
            raise PermissionError("Must be run as Administrator on Windows")
    else:
        if not linux_is_root():
            raise PermissionError("Must be run as root (sudo) on Linux")


def find_target(plat: str):
    if plat == "win":
        return windows_find_preferred()
    return linux_find_preferred()


def apply_mac(plat: str, target, new_mac: str) -> bool:
    if plat == "win":
        subkey, desc, _ = target
        ok = windows_set_mac(subkey, new_mac)
        if ok:
            windows_restart([desc, "Wi-Fi", "WLAN"])
        return ok
    else:
        iface, _, _ = target
        return linux_set_mac(iface, new_mac)


# ============================================================
# GUI
# ============================================================

def gui_main(plat: str):
    if not HAS_GUI:
        print("easygui not installed. Install with: pip install easygui")
        sys.exit(1)

    try:
        check_privileges(plat)
    except PermissionError as e:
        easygui.msgbox(str(e), title="Privilege error")
        return

    mode = easygui.buttonbox(
        f"Platform: {plat.upper()}\n\nChoose action:",
        title="MAC Changer",
        choices=["Find (generate)", "Assign (enter MAC)", "Reset to AABBCCDDEEFF", "Quit"]
    )
    if mode in (None, "Quit"):
        return

    target = find_target(plat)
    if not target:
        easygui.msgbox("No usable network interface/adapter found.", title="Error")
        return

    if plat == "win":
        ident = target[1]
        old_mac = target[2]
    else:
        ident = f"{target[0]} ({target[1]})"
        old_mac = target[2]

    # Reset
    if mode.startswith("Reset"):
        if not easygui.ynbox(
            f"Target: {ident}\nCurrent: {old_mac or '(none)'}\n\n"
            f"Set to {FALLBACK_MAC}?",
            title="Confirm reset"
        ):
            return
        if apply_mac(plat, target, FALLBACK_MAC):
            time.sleep(4)
            easygui.msgbox(f"MAC set to {FALLBACK_MAC}", title="Done")
        else:
            easygui.msgbox("Failed to change MAC.", title="Error")
        return

    # Find / Assign
    if mode.startswith("Find"):
        use_uaa = easygui.ynbox(
            "Generate UAA (Universally Administered)?\n\n"
            "No = LAA (recommended)\nYes = UAA",
            title="Address type", default_choice="No"
        )
        new_mac = generate_mac(use_uaa=bool(use_uaa))
        easygui.msgbox(f"Generated MAC:\n\n{new_mac}", title="Generated")
    else:
        while True:
            raw = easygui.enterbox("Enter MAC (12 hex digits):", title="Assign MAC")
            if not raw:
                return
            try:
                new_mac = normalize_mac(raw)
                if easygui.ynbox(
                    f"Entered: {raw}\nVerified: {new_mac}\n\nCorrect?",
                    title="Verify MAC"
                ):
                    break
            except ValueError as e:
                easygui.msgbox(str(e), title="Invalid MAC")

    if not easygui.ynbox(
        f"Target : {ident}\nOld MAC : {old_mac or '(none)'}\nNew MAC : {new_mac}\n\nApply?",
        title="Confirm"
    ):
        return

    if not apply_mac(plat, target, new_mac):
        easygui.msgbox("Failed to apply MAC.", title="Error")
        return

    easygui.msgbox("MAC changed. Checking connectivity…", title="Working")
    time.sleep(6)

    if has_connectivity():
        easygui.msgbox(f"Success!\n\nCurrent MAC: {new_mac}", title="Done")
    else:
        apply_mac(plat, target, FALLBACK_MAC)
        time.sleep(4)
        if has_connectivity():
            easygui.msgbox(f"Fell back to {FALLBACK_MAC} (connectivity restored)", title="Fallback")
        else:
            easygui.msgbox("No connectivity even after fallback.", title="Warning")


# ============================================================
# CLI
# ============================================================

def cli_main(plat: str, args):
    try:
        check_privileges(plat)
    except PermissionError as e:
        print(f"[!] {e}")
        sys.exit(1)

    target = find_target(plat)
    if not target:
        print("[!] No usable interface/adapter found.")
        sys.exit(1)

    if plat == "win":
        print(f"Selected: {target[1]}")
    else:
        print(f"Selected: {target[0]} ({target[1]})")

    if args.mode == "reset":
        new_mac = FALLBACK_MAC
        print(f"Resetting to {new_mac}")
    elif args.mode == "assign":
        if not args.mac:
            print("[!] assign requires --mac")
            sys.exit(1)
        new_mac = normalize_mac(args.mac)
        print(f"Verified MAC: {new_mac}")
    else:  # find
        new_mac = generate_mac(use_uaa=args.uaa)
        print(f"Generated: {new_mac}")

    if not apply_mac(plat, target, new_mac):
        sys.exit(1)

    time.sleep(6)
    if has_connectivity():
        print(f"[+] Success – {new_mac}")
    else:
        print(f"[!] No connectivity – falling back to {FALLBACK_MAC}")
        apply_mac(plat, target, FALLBACK_MAC)


# ============================================================
# Entry point
# ============================================================

def main():
    # Manual pre-parsing so "win"/"lin" can appear first
    raw = sys.argv[1:]

    plat = None
    if raw and raw[0].lower() in ("win", "lin", "windows", "linux"):
        p = raw[0].lower()
        plat = "win" if p.startswith("win") else "lin"
        remaining = raw[1:]
    else:
        remaining = raw
        try:
            plat = detect_platform()
        except RuntimeError as e:
            print(f"[!] {e}")
            sys.exit(1)

    # No arguments → GUI
    if not remaining:
        gui_main(plat)
        return

    parser = argparse.ArgumentParser(description="Unified MAC changer (Windows/Linux)")
    parser.add_argument("mode", choices=["find", "assign", "reset"])
    parser.add_argument("--mac", help="MAC address for assign mode")
    parser.add_argument("--uaa", action="store_true", help="Generate UAA instead of LAA")
    args = parser.parse_args(remaining)

    cli_main(plat, args)


if __name__ == "__main__":
    main()
