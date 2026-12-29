"""Asks for the PC name and dashboard password, then writes data/config.json.

    python setup.py              first-time setup (does nothing if already set up)
    python setup.py --password   change the password and sign out every device
"""
import getpass
import platform
import secrets
import sys

from common import CONFIG, hash_password, new_config, read_json, write_json

MIN_LENGTH = 10


def ask_password():
    while True:
        first = getpass.getpass(f"Dashboard password (at least {MIN_LENGTH} characters, hidden while typing): ")
        if len(first) < MIN_LENGTH:
            print("  Too short, try again.")
            continue
        if getpass.getpass("Type it again: ") != first:
            print("  Those didn't match, try again.")
            continue
        return first


def main():
    cfg = read_json(CONFIG, None)
    if cfg and "--password" not in sys.argv:
        print("Already set up, keeping your name and password.")
        return
    if cfg:
        cfg["pw_salt"] = secrets.token_hex(16)
        cfg["pw_hash"] = hash_password(ask_password(), cfg["pw_salt"])
        write_json(CONFIG, cfg)
        print("Password changed. Every device is signed out within a few seconds.")
        return
    default = platform.node() or "Home PC"
    name = input(f"Name for this PC [{default}]: ").strip() or default
    write_json(CONFIG, new_config(name[:40], ask_password()))
    print("Saved.")


if __name__ == "__main__":
    main()
