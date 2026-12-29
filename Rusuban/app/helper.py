"""Rusuban helper. Runs inside your signed-in Windows session.

Captures the screen while someone is watching from the dashboard, and plays back
their mouse and keyboard. Nothing is shown on the PC and nothing is recorded or saved.
"""
import asyncio
import getpass
import io
import json
import logging
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from common import CONFIG, HELPER_ERROR, IS_WINDOWS, read_json, setup_logging

log = logging.getLogger("rusuban")


def report(err):
    """Leave the reason where the dashboard and the installer can show it."""
    try:
        HELPER_ERROR.write_text(f"{type(err).__name__}: {err}"[:300], "utf-8")
    except OSError:
        pass


if __name__ == "__main__":
    setup_logging("helper")  # before the imports below, so a failing one is logged too
    log.info("helper starting, Python %s", sys.version.split()[0])

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes
    # Work in real pixels, otherwise clicks land in the wrong place on scaled displays.
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()

try:
    import aiohttp
    import mss
    from PIL import Image
    from pynput import keyboard, mouse
except Exception as import_error:
    log.exception("a package could not be loaded")
    report(import_error)
    raise

QUALITY = {  # longest side, JPEG quality, frames per second
    "tiny": (640, 45, 1),       # dashboard preview on a phone
    "preview": (1120, 55, 3),   # dashboard preview on a computer
    "saver": (960, 45, 4),
    "balanced": (1440, 60, 8),
    "sharp": (2560, 78, 12),
}


# ---------------------------------------------------------------- Windows state

def is_locked():
    """True at the lock screen or an admin prompt, where Windows hides the desktop from apps."""
    if not IS_WINDOWS:
        return False
    user32 = ctypes.windll.user32
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    desk = user32.OpenInputDesktop(0, False, 0x0100)
    if not desk:
        return True
    user32.CloseDesktop(wintypes.HANDLE(desk))
    return False


def idle_seconds():
    if not IS_WINDOWS:
        return 0

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) // 1000


# ---------------------------------------------------------------- screen

class Screen:
    """Lives on one thread, because the capture library must."""

    def __init__(self):
        self.sct = None
        self.last = None

    def monitors(self):
        if self.sct is None:
            self.sct = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
        return self.sct.monitors[1:]

    def reopen(self):
        if self.sct is not None:
            try:
                self.sct.close()
            except Exception:
                pass
        self.sct = None

    def sizes(self):
        self.reopen()  # picks up monitors that were plugged in or resized
        return [dict(m) for m in self.monitors()]

    def grab(self, index, quality, force):
        """JPEG bytes, or None when nothing changed."""
        mons = self.monitors()
        mon = mons[index] if 0 <= index < len(mons) else mons[0]
        shot = self.sct.grab(mon)
        raw = bytes(shot.bgra)
        key = (index, quality, hash(raw))
        if key == self.last and not force:
            return None
        self.last = key
        longest, jpeg, _ = QUALITY[quality]
        img = Image.frombytes("RGB", shot.size, raw, "raw", "BGRX")
        if max(img.size) > longest:
            scale = longest / max(img.size)
            img = img.resize((round(img.width * scale), round(img.height * scale)),
                             Image.Resampling.BILINEAR)
        out = io.BytesIO()
        img.save(out, "JPEG", quality=jpeg)
        return out.getvalue()


# ---------------------------------------------------------------- mouse and keyboard

K = keyboard.Key
KEYS = {
    "Enter": K.enter, "Backspace": K.backspace, "Tab": K.tab, "Escape": K.esc, " ": K.space,
    "ArrowLeft": K.left, "ArrowRight": K.right, "ArrowUp": K.up, "ArrowDown": K.down,
    "Home": K.home, "End": K.end, "PageUp": K.page_up, "PageDown": K.page_down,
    "Delete": K.delete, "Insert": K.insert, "CapsLock": K.caps_lock, "PrintScreen": K.print_screen,
    "Shift": K.shift, "Control": K.ctrl, "Alt": K.alt, "AltGraph": K.alt_gr, "Meta": K.cmd,
    "ContextMenu": K.menu,
    **{f"F{i}": getattr(K, f"f{i}") for i in range(1, 13)},
}
SHORTCUT_KEYS = {K.ctrl, K.alt, K.cmd}
BUTTONS = {0: mouse.Button.left, 1: mouse.Button.middle, 2: mouse.Button.right}


class Input:
    def __init__(self):
        self.mouse = mouse.Controller()
        self.kb = keyboard.Controller()
        self.keys = {}      # browser key code -> key we pressed
        self.buttons = set()
        self.monitor = {"left": 0, "top": 0, "width": 1, "height": 1}

    def play(self, events):
        for e in events if isinstance(events, list) else []:
            try:
                self.one(e)
            except Exception as err:  # one bad event must not stop the rest
                log.warning("input skipped: %r", err)

    def one(self, e):
        kind = e["k"]
        if "x" in e and "y" in e:
            m = self.monitor
            x = min(max(float(e["x"]), 0), 1) * (m["width"] - 1)
            y = min(max(float(e["y"]), 0), 1) * (m["height"] - 1)
            self.mouse.position = (m["left"] + round(x), m["top"] + round(y))
        if kind == "down":
            self.buttons.add(e["b"])
            self.mouse.press(BUTTONS[e["b"]])
        elif kind == "up":
            self.buttons.discard(e["b"])
            self.mouse.release(BUTTONS[e["b"]])
        elif kind == "wheel":
            self.mouse.scroll(max(-20, min(20, int(e.get("dx", 0)))),
                              max(-20, min(20, int(e.get("dy", 0)))))
        elif kind == "keydown":
            key = self.translate(e["key"], e.get("code", ""))
            if key is not None:
                self.keys[e.get("code") or e["key"]] = key
                self.kb.press(key)
        elif kind == "keyup":
            key = self.keys.pop(e.get("code") or e["key"], None)
            if key is not None:
                self.kb.release(key)
        elif kind == "text":
            for ch in str(e["text"])[:5000].replace("\r", ""):
                if ord(ch) <= 0xFFFF:
                    self.kb.type(ch)

    def translate(self, key, code):
        if key in KEYS:
            return KEYS[key]
        if len(key) != 1 or ord(key) > 0xFFFF:
            return None
        # Ctrl+Shift+T arrives as "T". Shortcuts need the plain key, not the character.
        if SHORTCUT_KEYS & {k for k in self.keys.values() if isinstance(k, K)}:
            if code.startswith("Key") or code.startswith("Digit"):
                key = code[-1].lower()
        return keyboard.KeyCode.from_char(key)

    def release_all(self):
        for key in list(self.keys.values()):
            self.kb.release(key)
        for b in list(self.buttons):
            self.mouse.release(BUTTONS[b])
        self.keys.clear()
        self.buttons.clear()


# ---------------------------------------------------------------- main loop

class Helper:
    def __init__(self, cfg):
        self.cfg = cfg
        self.pool = ThreadPoolExecutor(1)
        self.screen = Screen()
        self.input = Input()
        self.stream = {"on": False, "quality": "balanced", "monitor": 0}
        self.force = False
        self.mons = []
        self.changed = asyncio.Event()

    async def on_thread(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(self.pool, fn, *args)

    async def send_info(self, ws):
        locked = is_locked()
        if not locked:
            try:
                self.mons = await self.on_thread(self.screen.sizes)
                self.pick_monitor()
            except Exception as err:
                log.info("can't read monitors: %s", err)
        await ws.send_str(json.dumps({
            "t": "info", "user": getpass.getuser(), "locked": locked, "idle": idle_seconds(),
            "monitors": [[m["width"], m["height"]] for m in self.mons],
        }))

    def pick_monitor(self):
        if self.mons:
            i = self.stream["monitor"]
            self.input.monitor = self.mons[i if 0 <= i < len(self.mons) else 0]

    async def info_loop(self, ws):
        was = None
        last = 0
        while True:
            locked = is_locked()
            if locked != was or time.monotonic() - last > 5:
                await self.send_info(ws)
                if was is None:
                    HELPER_ERROR.unlink(missing_ok=True)  # it works again
                was, last = locked, time.monotonic()
                self.force = self.force or not locked
            await asyncio.sleep(1)

    async def frame_loop(self, ws):
        cursor = None
        while True:
            if not self.stream["on"]:
                self.changed.clear()
                await self.changed.wait()
                continue
            began = time.monotonic()
            quality = self.stream["quality"]
            try:
                force, self.force = self.force, False
                data = await self.on_thread(self.screen.grab, self.stream["monitor"], quality, force)
                if data:
                    await ws.send_bytes(data)
                m = self.input.monitor
                x, y = self.input.mouse.position
                now = [round((x - m["left"]) / m["width"], 4), round((y - m["top"]) / m["height"], 4)]
                if now != cursor or force:
                    cursor = now
                    await ws.send_str(json.dumps({"t": "cur", "x": now[0], "y": now[1]}))
            except (ConnectionError, RuntimeError):
                raise
            except Exception as err:  # locked, or the display just changed
                log.info("no picture: %s", err)
                await self.on_thread(self.screen.reopen)
                self.force = True
                await asyncio.sleep(1)
            await asyncio.sleep(max(0.01, 1 / QUALITY[quality][2] - (time.monotonic() - began)))

    async def listen(self, ws):
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            data = json.loads(msg.data)
            kind = data.get("t")
            if kind == "stream":
                was_on = self.stream["on"]
                self.stream = {k: data[k] for k in ("on", "quality", "monitor")}
                self.pick_monitor()
                self.force = True
                self.changed.set()
            elif kind == "in":
                self.input.play(data.get("e"))
            elif kind == "release":
                self.input.release_all()
            elif kind == "lock" and IS_WINDOWS:
                ctypes.windll.user32.LockWorkStation()

    async def run(self):
        url = f"http://127.0.0.1:{self.cfg['port']}/ws/helper"
        waiting = False
        async with aiohttp.ClientSession(trust_env=False) as http:
            while True:
                try:
                    async with http.ws_connect(
                        url, heartbeat=15, headers={"X-Helper-Token": self.cfg["helper_token"]}
                    ) as ws:
                        log.info("connected")
                        waiting = False
                        jobs = [asyncio.create_task(j) for j in
                                (self.listen(ws), self.info_loop(ws), self.frame_loop(ws))]
                        done, rest = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
                        for job in rest:
                            job.cancel()
                        for job in done:
                            if job.exception():
                                log.error("connection ended", exc_info=job.exception())
                                if not isinstance(job.exception(), (ConnectionError, aiohttp.ClientError)):
                                    report(job.exception())
                except (aiohttp.ClientError, OSError, asyncio.TimeoutError) as err:
                    if not waiting:
                        log.info("waiting for the server: %s", err)
                    waiting = True
                # Losing the server means nobody is watching any more.
                self.input.release_all()
                self.stream["on"] = False
                await asyncio.sleep(3)


def already_running():
    """Two things start the helper, so a missed one doesn't matter. Only the first copy stays."""
    if not IS_WINDOWS:
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    already_running.handle = kernel32.CreateMutexW(None, False, "Local\\RusubanHelper")
    return ctypes.get_last_error() == 183


if __name__ == "__main__":
    if already_running():
        log.info("another copy is already running, closing this one")
        sys.exit(0)
    config = read_json(CONFIG, None)
    if not config:
        sys.exit("Not set up yet. Run setup.py first.")
    try:
        async def main():
            await Helper(config).run()
        asyncio.run(main())
    except Exception as crash:
        log.exception("helper stopped")
        report(crash)
        raise
