"""Shared paths, config and small helpers."""
import hashlib
import hmac
import json
import logging
import logging.handlers
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DATA = Path(os.environ.get("RUSUBAN_DATA") or ROOT / "data")
CONFIG = DATA / "config.json"
HISTORY = DATA / "history.json"
SESSIONS = DATA / "sessions.json"
HELPER_ERROR = DATA / "helper-error.txt"  # why the screen part last failed, shown on the dashboard

IS_WINDOWS = sys.platform == "win32"


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, value):
    """Write through a temp file so a power cut can't leave half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=1), "utf-8")
    os.replace(tmp, path)


def hash_password(password, salt):
    return hashlib.scrypt(
        password.encode("utf-8"), salt=bytes.fromhex(salt), n=2**14, r=8, p=1
    ).hex()


def check_password(password, cfg):
    return hmac.compare_digest(hash_password(password, cfg["pw_salt"]), cfg["pw_hash"])


def new_config(name, password, port=8420):
    salt = secrets.token_hex(16)
    return {
        "name": name,
        "port": port,
        "pw_salt": salt,
        "pw_hash": hash_password(password, salt),
        "helper_token": secrets.token_urlsafe(32),
        "ntfy_topic": "rusuban-" + secrets.token_urlsafe(18).replace("_", "x").replace("-", "y"),
        "alerts": False,
    }


def setup_logging(which):
    DATA.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        DATA / f"{which}.log", maxBytes=500_000, backupCount=1, encoding="utf-8"
    )
    handlers = [handler]
    # pythonw.exe has no console, so stderr can be None
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO, handlers=handlers, format="%(asctime)s %(levelname)s %(message)s"
    )
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
