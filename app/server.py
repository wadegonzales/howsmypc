"""Rusuban server.

Starts with Windows, before anyone signs in. It knows when the PC is on, serves
the dashboard, and passes the screen and input between your browser and
helper.py, which runs inside your signed-in Windows session.

It listens on 127.0.0.1 only. Tailscale is what makes it reachable from your phone.
"""
import asyncio
import json
import logging
import os
import secrets
import subprocess
import sys
import time
from datetime import datetime
from urllib.parse import urlsplit

import aiohttp
import psutil
from aiohttp import WSMsgType, web

from common import (CONFIG, HELPER_ERROR, HISTORY, IS_WINDOWS, SESSIONS, WEB, check_password,
                    read_json, setup_logging, write_json)

log = logging.getLogger("rusuban")

COOKIE = "rusuban"
SESSION_DAYS = 30
KEEP_HISTORY_DAYS = 60
TICK = 5            # seconds between heartbeats
SLEEP_GAP = 60      # a heartbeat this late means the PC was asleep
RESTART_GRACE = 120 # app restarted, PC stayed on
MAX_IN_FLIGHT = 2   # frames sent but not yet drawn, so slow links don't lag behind
QUALITIES = ("tiny", "preview", "saver", "balanced", "sharp")  # lowest first
NTFY = os.environ.get("RUSUBAN_NTFY", "https://ntfy.sh")


# ---------------------------------------------------------------- on/off history

class History:
    """List of [start, end] times the PC was on. `end` moves forward while it runs."""

    def __init__(self):
        self.spans = [s for s in read_json(HISTORY, []) if isinstance(s, list) and len(s) == 2]
        self.saved = 0

    def begin(self, now, boot):
        """Called once at startup. Returns True if the PC was just turned on."""
        last_end = self.spans[-1][1] if self.spans else 0
        if self.spans and now - last_end < RESTART_GRACE and boot <= last_end:
            self.spans[-1][1] = now
            self.save(now)
            return False
        # Fast Startup leaves the boot time in the past, so only trust a recent one.
        fresh = last_end < boot <= now and now - boot < 600
        self.spans.append([boot if fresh else now, now])
        self.save(now)
        return True

    def beat(self, now):
        """Returns the seconds asleep if the PC just woke up, otherwise 0."""
        gap = now - self.spans[-1][1]
        if gap > SLEEP_GAP:
            self.spans.append([now, now])
            self.save(now)
            return gap
        if gap > 0:
            self.spans[-1][1] = now
        if now - self.saved >= 30:
            self.save(now)
        return 0

    def save(self, now):
        cutoff = now - KEEP_HISTORY_DAYS * 86400
        self.spans = [s for s in self.spans if s[1] > cutoff]
        self.saved = now
        try:
            write_json(HISTORY, self.spans)
        except OSError:
            log.exception("could not save history")


# ---------------------------------------------------------------- app state

class Viewer:
    def __init__(self, ws):
        self.ws = ws
        self.wake = asyncio.Event()
        self.credit = MAX_IN_FLIGHT
        self.sent = 0
        self.quality = "tiny"


class State:
    def __init__(self):
        self.cfg = read_json(CONFIG, None)
        if not self.cfg:
            sys.exit("Not set up yet. Run setup.py first.")
        now = time.time()
        self.sessions = {k: v for k, v in read_json(SESSIONS, {}).items() if v > now}
        self.history = History()
        self.helper = None
        self.helper_info = {}
        self.viewers = set()
        self.frame = None
        self.frame_seq = 0
        self.monitor = 0
        self.failed = 0
        self.locked_until = 0
        self.tasks = set()

    def pick_up_new_password(self):
        """'Change password.bat' edits the file; sign everyone out when it does."""
        fresh = read_json(CONFIG, None)
        if fresh and fresh.get("pw_hash") != self.cfg["pw_hash"]:
            self.cfg.update(pw_hash=fresh["pw_hash"], pw_salt=fresh["pw_salt"])
            self.sessions = {}
            self.failed = self.locked_until = 0
            write_json(SESSIONS, {})
            for viewer in list(self.viewers):
                self.spawn(viewer.ws.close())
            log.info("password changed, everyone signed out")

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def to_helper(self, msg):
        if self.helper is not None and not self.helper.closed:
            try:
                await self.helper.send_str(json.dumps(msg))
            except (ConnectionError, RuntimeError):
                pass

    async def to_viewers(self, msg):
        text = json.dumps(msg)
        for v in list(self.viewers):
            try:
                await v.ws.send_str(text)
            except (ConnectionError, RuntimeError):
                pass

    async def set_stream(self):
        # With several devices watching, everyone gets the best picture any of them asked for.
        best = max((v.quality for v in self.viewers), key=QUALITIES.index, default="tiny")
        await self.to_helper({"t": "stream", "on": bool(self.viewers), "quality": best,
                              "monitor": self.monitor})


STATE = web.AppKey("state", State)


# ---------------------------------------------------------------- phone alerts (ntfy)

async def send_alert(state, title, body, force=False, tries=8):
    if not (state.cfg.get("alerts") or force):
        return False
    # Wi-Fi is often not up yet right after boot, so keep trying for a few minutes.
    for attempt in range(tries):
        try:
            timeout = aiohttp.ClientTimeout(total=15)
            async with aiohttp.ClientSession(timeout=timeout) as http:
                async with http.post(NTFY, json={
                    "topic": state.cfg["ntfy_topic"], "title": title, "message": body,
                }) as res:
                    if res.status < 300:
                        return True
                    log.warning("ntfy answered %s", res.status)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            log.info("alert not sent yet: %s", err)
        if attempt < tries - 1:
            await asyncio.sleep(min(60, 5 * 2**attempt))
    return False


def clock(ts=None):
    return datetime.fromtimestamp(ts or time.time()).strftime("%I:%M %p").lstrip("0")


async def heartbeat(app):
    state = app[STATE]
    name = state.cfg["name"]
    if state.history.begin(time.time(), psutil.boot_time()):
        started = state.history.spans[-1][0]
        log.info("PC turned on at %s", clock(started))
        state.spawn(send_alert(state, f"{name} turned on", f"On since {clock(started)}."))
    psutil.cpu_percent()
    while True:
        await asyncio.sleep(TICK)
        try:
            state.pick_up_new_password()
            gap = state.history.beat(time.time())
            if gap:
                log.info("PC back after %.0f s", gap)
                state.spawn(send_alert(state, f"{name} is on again", f"Woke up at {clock()}."))
        except Exception:
            log.exception("heartbeat")


# ---------------------------------------------------------------- sign-in

def signed_in(request):
    state = request.app[STATE]
    token = request.cookies.get(COOKIE)
    return bool(token) and state.sessions.get(token, 0) > time.time()


def same_origin(request):
    origin = request.headers.get("Origin")
    return bool(origin) and urlsplit(origin).netloc == request.host


@web.middleware
async def guard(request, handler):
    path = request.path
    if path.startswith("/api/") or path == "/ws/view":
        if (request.method != "GET" or path == "/ws/view") and not same_origin(request):
            raise web.HTTPForbidden(text="Wrong origin")
        if path not in ("/api/login", "/api/me") and not signed_in(request):
            return web.json_response({"error": "Sign in first"}, status=401)
    response = await handler(request)
    if not response.prepared:
        response.headers.update({
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy":
                "default-src 'self'; img-src 'self' blob: data:; frame-ancestors 'none'; base-uri 'none'; "
                f"connect-src 'self' ws://{request.host} wss://{request.host}",
        })
        response.headers["Cache-Control"] = "no-store" if path.startswith("/api/") else "no-cache"
    return response


async def read_body(request):
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="Expected a JSON object")
    return body


async def me(request):
    state = request.app[STATE]
    ok = signed_in(request)
    return web.json_response({"signedIn": ok, "name": state.cfg["name"] if ok else None})


async def login(request):
    state = request.app[STATE]
    now = time.time()
    if now < state.locked_until:
        wait = int((state.locked_until - now) // 60) + 1
        return web.json_response(
            {"error": f"Too many wrong tries. Try again in {wait} min."}, status=429)
    password = str((await read_body(request)).get("password", ""))[:200]
    # Count the try before the slow check, so parallel guesses can't slip past the limit.
    state.failed += 1
    if state.failed >= 5:
        state.locked_until = now + min(3600, 60 * 2 ** (state.failed - 5))
    ok = await asyncio.get_running_loop().run_in_executor(None, check_password, password, state.cfg)
    if not ok:
        log.warning("wrong password (%s in a row)", state.failed)
        return web.json_response({"error": "That password isn't right."}, status=401)
    state.failed = 0
    state.locked_until = 0
    token = secrets.token_urlsafe(32)
    state.sessions[token] = now + SESSION_DAYS * 86400
    write_json(SESSIONS, state.sessions)
    response = web.json_response({"signedIn": True, "name": state.cfg["name"]})
    response.set_cookie(
        COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="Strict",
        secure=request.headers.get("X-Forwarded-Proto") == "https")
    return response


async def logout(request):
    state = request.app[STATE]
    state.sessions.pop(request.cookies.get(COOKIE), None)
    write_json(SESSIONS, state.sessions)
    response = web.json_response({"signedIn": False})
    response.del_cookie(COOKIE)
    return response


# ---------------------------------------------------------------- status and actions

def windows_user():
    """Who is signed in to Windows, asked directly, so it works even if the helper isn't running."""
    try:
        names = [u.name for u in psutil.users() if u.name]
        return names[0] if names else None
    except Exception:
        return None


def helper_problem():
    try:
        return HELPER_ERROR.read_text("utf-8")[:300]
    except OSError:
        return None


async def helper_state(request):
    """For the installer on this PC only: is the screen part connected?"""
    require_helper_token(request)
    state = request.app[STATE]
    return web.json_response({"connected": state.helper is not None, "problem": helper_problem()})


async def status(request):
    state = request.app[STATE]
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(os.environ.get("SystemDrive", "") + os.sep)
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    connected = state.helper is not None
    info = state.helper_info if connected else {}
    now = time.time()
    return web.json_response({
        "name": state.cfg["name"],
        "now": now,
        "since": state.history.spans[-1][0],
        "history": [s for s in state.history.spans if s[1] > now - 8 * 86400],
        "session": {
            "active": connected,
            "user": info.get("user") or windows_user(),
            "problem": None if connected else helper_problem(),
            "locked": bool(info.get("locked")),
            "idle": info.get("idle"),
        },
        "cpu": psutil.cpu_percent(),
        "memory": {"percent": memory.percent, "used": memory.total - memory.available,
                   "total": memory.total},
        "disk": {"percent": disk.percent, "free": disk.free, "total": disk.total},
        "battery": {"percent": round(battery.percent), "charging": bool(battery.power_plugged)}
                   if battery else None,
        "alerts": {"on": bool(state.cfg.get("alerts")), "topic": state.cfg["ntfy_topic"]},
    })


async def alerts(request):
    state = request.app[STATE]
    body = await read_body(request)
    if body.get("test"):
        ok = await send_alert(state, state.cfg["name"], "Test alert. It works.", force=True, tries=1)
        return web.json_response({"sent": ok}, status=200 if ok else 502)
    state.cfg["alerts"] = bool(body.get("on"))
    write_json(CONFIG, state.cfg)
    return web.json_response({"on": state.cfg["alerts"]})


def run_power(action):
    if not IS_WINDOWS:
        log.info("power action (not Windows, doing nothing): %s", action)
        return
    if action == "sleep":
        import ctypes
        ctypes.windll.powrprof.SetSuspendState(0, 0, 0)
    else:
        flag = {"restart": "/r", "shutdown": "/s"}[action]
        subprocess.Popen(["shutdown", flag, "/t", "5"], creationflags=subprocess.CREATE_NO_WINDOW)


async def power(request):
    state = request.app[STATE]
    action = (await read_body(request)).get("action")
    if action not in ("lock", "sleep", "restart", "shutdown"):
        raise web.HTTPBadRequest(text="Unknown action")
    log.info("power action: %s", action)
    if action == "lock":
        if state.helper is None:
            return web.json_response({"error": "Nobody is signed in, so it's already locked."}, status=409)
        await state.to_helper({"t": "lock"})
    else:
        # Answer first, then act, so the phone hears back before the PC goes away.
        asyncio.get_running_loop().call_later(
            1, lambda: asyncio.get_running_loop().run_in_executor(None, run_power, action))
    return web.json_response({"ok": True})


# ---------------------------------------------------------------- live screen

async def push_frames(state, viewer):
    try:
        while not viewer.ws.closed:
            await viewer.wake.wait()
            viewer.wake.clear()
            if viewer.credit > 0 and state.frame and viewer.sent < state.frame_seq:
                viewer.credit -= 1
                viewer.sent = state.frame_seq
                await viewer.ws.send_bytes(state.frame)
    except (ConnectionError, RuntimeError):
        pass


async def view_socket(request):
    state = request.app[STATE]
    ws = web.WebSocketResponse(heartbeat=15, max_msg_size=64 * 1024, compress=False)
    await ws.prepare(request)
    viewer = Viewer(ws)
    state.viewers.add(viewer)
    pusher = asyncio.create_task(push_frames(state, viewer))
    log.info("screen opened (%s watching)", len(state.viewers))
    try:
        await ws.send_str(json.dumps({"t": "info", "helper": state.helper is not None,
                                      **state.helper_info}))
        state.frame = None  # never flash an old picture
        await state.set_stream()
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
                kind = data.get("t")
            except (ValueError, AttributeError):
                continue
            if kind == "ack":
                viewer.credit = min(MAX_IN_FLIGHT, viewer.credit + 1)
                viewer.wake.set()
            elif kind == "in":
                await state.to_helper({"t": "in", "e": data.get("e")})
            elif kind == "stream":
                if data.get("quality") in QUALITIES:
                    viewer.quality = data["quality"]
                if isinstance(data.get("monitor"), int):
                    state.monitor = data["monitor"]
                await state.set_stream()
    finally:
        state.viewers.discard(viewer)
        pusher.cancel()
        await state.to_helper({"t": "release"})  # let go of any held key or button
        await state.set_stream()
        log.info("screen closed (%s watching)", len(state.viewers))
    return ws


def require_helper_token(request):
    token = request.headers.get("X-Helper-Token", "")
    # The helper connects directly on this PC. Anything that came through Tailscale is refused.
    if "X-Forwarded-For" in request.headers or not secrets.compare_digest(
            token.encode(), request.app[STATE].cfg["helper_token"].encode()):
        raise web.HTTPForbidden()


async def helper_socket(request):
    state = request.app[STATE]
    require_helper_token(request)
    ws = web.WebSocketResponse(heartbeat=15, max_msg_size=16 * 1024 * 1024, compress=False)
    await ws.prepare(request)
    if state.helper is not None:
        await state.helper.close()
    state.helper = ws
    log.info("helper connected")
    await state.set_stream()
    try:
        async for msg in ws:
            if msg.type == WSMsgType.BINARY:
                state.frame = msg.data
                state.frame_seq += 1
                for v in state.viewers:
                    v.wake.set()
            elif msg.type == WSMsgType.TEXT:
                data = json.loads(msg.data)
                if data.get("t") == "info":
                    data.pop("t")
                    state.helper_info = data
                    await state.to_viewers({"t": "info", "helper": True, **data})
                elif data.get("t") == "cur":
                    await state.to_viewers(data)
    finally:
        if state.helper is ws:
            state.helper = None
            state.helper_info = {}
            state.frame = None
            await state.to_viewers({"t": "info", "helper": False})
            log.info("helper disconnected")
    return ws


# ---------------------------------------------------------------- wiring

async def index(_):
    return web.FileResponse(WEB / "index.html")


def make_app():
    app = web.Application(middlewares=[guard], client_max_size=64 * 1024)
    app[STATE] = State()
    app.router.add_get("/", index)
    app.router.add_get("/api/me", me)
    app.router.add_post("/api/login", login)
    app.router.add_post("/api/logout", logout)
    app.router.add_get("/api/status", status)
    app.router.add_post("/api/power", power)
    app.router.add_post("/api/alerts", alerts)
    app.router.add_get("/ws/view", view_socket)
    app.router.add_get("/ws/helper", helper_socket)
    app.router.add_get("/ws/helper/state", helper_state)
    app.router.add_static("/", WEB)

    async def background(app):
        task = asyncio.create_task(heartbeat(app))
        yield
        task.cancel()
        app[STATE].history.save(time.time())

    app.cleanup_ctx.append(background)
    return app


if __name__ == "__main__":
    setup_logging("server")
    try:
        application = make_app()
        web.run_app(application, host="127.0.0.1", port=application[STATE].cfg["port"], print=None)
    except Exception:
        log.exception("server stopped")
        raise
