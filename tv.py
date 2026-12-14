"""LG webOS TV control layer (wraps pywebostv).

Fixes over the previous version:
  * launch_app / power_off / get_apps used the wrong pywebostv call signature
    (send_message(request_type, uri, payload)) and always raised TypeError.
  * connect() now reports pairing progress ("prompt" -> "registered") so the UI
    can tell the user to approve the connection on the TV.
  * Falls back from wss:3001 to ws:3000, fails fast when the TV is unreachable,
    and reconnects the pointer channel automatically if it drops.
"""

import copy
import json
import socket
import threading
import time
from queue import Empty

from pywebostv.connection import REGISTRATION_PAYLOAD, WebOSClient
from pywebostv.controls import InputControl


# ============================================================
# ERRORS
# ============================================================

class TVError(Exception):
    """Base class: the message is safe to show to the user.
    `details` holds the raw technical text for the "Copy details" button."""

    def __init__(self, message, details=""):
        super().__init__(message)
        self.details = details or message


class TVUnreachable(TVError):
    pass


class PairingTimeout(TVError):
    pass


class PairingDenied(TVError):
    pass


class _Rejected(Exception):
    """The TV answered the pairing request with an error."""

    def __init__(self, raw, denied=False, blacklisted=False):
        super().__init__(raw)
        self.raw, self.denied, self.blacklisted = raw, denied, blacklisted


# ============================================================
# HELPERS
# ============================================================

BUTTONS = (
    "up", "down", "left", "right", "ok", "home", "back", "menu", "exit", "info",
    "dash", "asterisk", "cc", "volume_up", "volume_down", "mute", "channel_up",
    "channel_down", "play", "pause", "stop", "rewind", "fastforward",
    "red", "green", "yellow", "blue",
) + tuple("num_%d" % n for n in range(10))

_ALIASES = {"fast_forward": "fastforward"}


def _port_open(host, port, timeout=2.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex((host, port)) == 0
    except OSError:
        return False
    finally:
        s.close()


# ============================================================
# REAL TV
# ============================================================

class LGTV:

    def __init__(self, host, client_key="", manifest=""):
        self.host = str(host).strip()
        self.client_key = client_key or ""
        self.manifest = manifest or ""          # "signed" | "unsigned" | "" (unknown / old key)
        self.client = None
        self.input = None
        self.connected = False
        self.input_connected = False
        self._lock = threading.RLock()          # connection state
        self._input_lock = threading.RLock()    # pointer / key channel

    # ---------------- connection ----------------

    def connect(self, on_status=None):
        """Open the connection and pair. Blocks (up to ~65 s while the user
        approves the prompt on the TV). on_status receives "prompt" and
        "registered". Returns the client key to store for next time; the manifest
        style it was issued under is left in self.manifest.

        Newer LG firmware (webOS 26) rejects the classic *signed* pairing request
        with "403 blacklisted certificate" before it shows any prompt. When that
        happens the app pairs again with an *unsigned* manifest, and any key saved
        by an older version is discarded (it may carry no permissions)."""
        notify = on_status or (lambda s: None)
        if not self.host:
            raise TVError("No TV address was given.")

        ports = []
        if _port_open(self.host, 3001):
            ports.append(True)       # wss://:3001  (newer webOS requires this)
        if _port_open(self.host, 3000):
            ports.append(False)      # ws://:3000
        if not ports:
            raise TVUnreachable(
                "Can't reach %s. Make sure the TV is on (not in standby) and on the same "
                "network as this computer." % self.host,
                "ports 3000 and 3001 are closed on %s" % self.host)

        log = []
        outcome = {"denied": None, "timeout": None, "stop": False}
        styles = ["unsigned"] if self.manifest == "unsigned" else ["signed", "unsigned"]

        for secure in ports:
            for style in styles:
                # A key is only trusted with the manifest style it was issued under.
                keys = [""]
                if self.client_key and (style == self.manifest or (style == "signed" and not self.manifest)):
                    keys = [self.client_key, ""]
                for key in keys:
                    label = "%s:%d  %s manifest, %s" % (
                        self.host, 3001 if secure else 3000, style,
                        "saved key" if key else "new pairing")
                    client = None
                    try:
                        client = self._open(secure)
                        new_key = self._register(client, key, style, notify)
                    except _Rejected as exc:
                        log.append("%s -> TV said: %s" % (label, exc.raw))
                        self._quiet_close(client)
                        if exc.blacklisted:
                            break                              # signed manifest is blocked: go unsigned
                        if exc.denied and not key:
                            outcome["denied"], outcome["stop"] = exc, True
                            break                              # user pressed No: stop
                        continue                               # stale key -> pair afresh
                    except PairingTimeout as exc:
                        log.append("%s -> %s" % (label, exc))
                        self._quiet_close(client)
                        outcome["timeout"], outcome["stop"] = exc, True
                        break
                    except Exception as exc:
                        log.append("%s -> %s: %s" % (label, type(exc).__name__, exc))
                        self._quiet_close(client)
                        break                                  # try the next manifest / port
                    else:
                        self.client, self.client_key, self.manifest = client, new_key, style
                        self.input = InputControl(client)
                        self.connected = True
                        try:                                   # open the pointer channel now
                            self._ensure_input()
                        except Exception as exc:
                            print("[TV] pointer channel not ready yet:", type(exc).__name__, exc)
                        return self.client_key
                if outcome["stop"]:
                    break
            if outcome["stop"]:
                break

        details = "\n".join(log)
        if outcome["denied"]:
            raise PairingDenied(
                "The TV refused the connection. On the TV, choose “Yes” / “Allow” when it asks. "
                "If it never asks, enable “LG Connect Apps” in the TV's network settings.",
                details)
        if outcome["timeout"]:
            raise PairingTimeout(
                "The TV didn't get an answer to its pairing prompt in time. Press Try again, then "
                "approve it on the TV with its remote.", details)
        raise TVError(
            "Couldn't pair with %s. Press “Copy details” and send them to me." % self.host, details)

    def _open(self, secure):
        client = WebOSClient(self.host, secure=secure)
        client.connect()
        return client

    @staticmethod
    def _payload(style, key):
        """Registration request. "unsigned" drops the signature blocks (which webOS 26
        blacklists) and merges their permissions into the main list."""
        payload = copy.deepcopy(REGISTRATION_PAYLOAD)
        payload.pop("client-key", None)
        if style == "unsigned":
            m = payload["manifest"]
            signed = m.pop("signed", {}) or {}
            m.pop("signatures", None)
            m["permissions"] = list(dict.fromkeys(list(m.get("permissions", [])) +
                                                  list(signed.get("permissions", []))))
        if key:
            payload["client-key"] = key
        return payload

    @classmethod
    def _register(cls, client, key, style, notify, wait=65):
        """Send the pairing request and read the TV's real reply (pywebostv's own
        register() throws that reply away and raises a generic error)."""
        q = client.send_message("register", None, cls._payload(style, key), get_queue=True)
        deadline = time.time() + wait
        while True:
            if client.terminated:
                raise _Rejected("the TV closed the connection during pairing")
            try:
                item = q.get(block=True, timeout=0.5)
            except Empty:
                if time.time() > deadline:
                    raise PairingTimeout("no answer from the TV to the pairing request")
                continue
            body = item.get("payload") or {}
            kind = item.get("type")
            if body.get("pairingType") == "PROMPT":
                notify("prompt")
                deadline = time.time() + wait                 # user is looking at the TV now
            elif kind == "registered":
                notify("registered")
                return body.get("client-key") or key
            else:
                raw = json.dumps(item, default=str)[:400]
                text = (str(item.get("error", "")) + " " + str(body.get("errorText", ""))).lower()
                raise _Rejected(raw,
                                denied=("denied" in text or "cancel" in text),
                                blacklisted="blacklist" in text)

    def is_alive(self):
        c = self.client
        return bool(self.connected and c is not None and not c.terminated)

    is_connected = is_alive

    def disconnect(self):
        with self._lock:
            inp, client = self.input, self.client
            self.input = self.client = None
            self.connected = False
            was_input, self.input_connected = self.input_connected, False
        if inp is not None and was_input:
            try:
                inp.disconnect_input()
            except Exception:
                pass
        self._quiet_close(client)

    @staticmethod
    def _quiet_close(client):
        try:
            if client is not None:
                client.close()
        except Exception:
            pass

    # ---------------- raw requests ----------------

    def _request(self, uri, payload=None, timeout=8):
        client = self.client
        if client is None or not self.connected:
            raise TVError("The TV isn't connected.")
        queue = client.send_message("request", uri, payload or {}, get_queue=True)
        try:
            res = queue.get(timeout=timeout, block=True)
        except Empty:
            raise TVError("The TV didn't answer in time.")
        if res.get("type") == "error":
            err = str(res.get("error", "The TV reported an error."))
            if "401" in err or "insufficient permissions" in err.lower():
                raise TVError("The TV didn't allow this action (%s). Open the TVs tab, press "
                              "Forget, then connect again and approve the prompt." % err, err)
            raise TVError(err)
        body = res.get("payload") or {}
        if body.get("returnValue") is False:
            raise TVError(str(body.get("errorText") or "The TV refused the request."))
        return body

    send_message = _request

    # ---------------- keys / pointer ----------------

    def _ensure_input(self):
        if self.input is None:
            raise TVError("The TV isn't connected.")
        if not self.input_connected:
            self.input.connect_input()
            self.input_connected = True
        return self.input

    def _pointer(self, name, *args):
        with self._input_lock:
            for attempt in (1, 2):
                try:
                    return getattr(self._ensure_input(), name)(*args)
                except Exception:
                    self.input_connected = False       # force re-open on retry
                    if attempt == 2 or not self.is_alive():
                        raise

    def press(self, name):
        return self._pointer(_ALIASES.get(name, name))

    def __getattr__(self, name):                       # tv.volume_up(), tv.ok(), ...
        if name.startswith("_"):
            raise AttributeError(name)
        name = _ALIASES.get(name, name)
        if name in BUTTONS:
            return lambda: self._pointer(name)
        raise AttributeError(name)

    def number(self, n):
        n = int(n)
        if not 0 <= n <= 9:
            raise ValueError("Number must be between 0 and 9.")
        return self._pointer("num_%d" % n)

    def move_pointer(self, dx, dy):
        dx, dy = int(dx), int(dy)
        if dx or dy:
            return self._pointer("move", dx, dy)

    def click(self):
        return self._pointer("click")

    def scroll(self, dx=0, dy=1):
        return self._pointer("scroll", int(dx), int(dy))

    # ---------------- text entry (needs a text box focused on the TV) -------

    def _ime(self):
        if not self.is_alive() or self.input is None:
            raise TVError("The TV isn't connected.")
        return self.input

    def type_text(self, text):
        if text:
            return self._ime().type(str(text), timeout=5)

    def enter_text(self):
        return self._ime().enter(timeout=5)

    def delete_text(self, count=1):
        return self._ime().delete(int(count), timeout=5)

    # ---------------- apps / power ----------------

    def launch_app(self, app_ids):
        """Launch the first app id the TV knows (str or list of candidates)."""
        ids = [app_ids] if isinstance(app_ids, str) else list(app_ids)
        error = None
        for app_id in ids:
            try:
                return self._request("ssap://system.launcher/launch", {"id": app_id})
            except TVError as exc:
                error = exc
        raise error or TVError("No app id was given.")

    FALLBACK_APPS = [
        ("YouTube", "youtube.leanback.v4"), ("Netflix", "netflix"), ("Prime Video", "amazon"),
        ("Disney+", "com.disney.disneyplus-prod"), ("Live TV", "com.webos.app.livetv"),
        ("Web Browser", "com.webos.app.browser"), ("HDMI 1", "com.webos.app.hdmi1"),
        ("HDMI 2", "com.webos.app.hdmi2"), ("HDMI 3", "com.webos.app.hdmi3"),
        ("HDMI 4", "com.webos.app.hdmi4"), ("LG Content Store", "com.webos.app.discovery"),
        ("Settings", "com.palm.app.settings"), ("Home Dashboard", "com.webos.app.home"),
        ("Photos & Videos", "com.webos.app.igallery"), ("Screen Share", "com.webos.app.screenshare"),
    ]

    def get_apps(self):
        try:
            return self._list_apps()
        except TVError as exc:
            if "didn't allow" in str(exc) or "401" in str(exc):
                # webOS 26 may withhold the installed-apps permission from unsigned clients
                return [{"id": i, "title": t} for t, i in self.FALLBACK_APPS]
            raise

    def _list_apps(self):
        body = self._request("ssap://com.webos.applicationManager/listApps", timeout=15)
        apps = [{"id": a["id"], "title": a.get("title") or a["id"]}
                for a in body.get("apps", []) if a.get("visible", True) and a.get("id")]
        apps.sort(key=lambda a: a["title"].lower())
        return apps

    def power_off(self):
        return self._request("ssap://system/turnOff")


# ============================================================
# DEMO TV  (python main.py --demo)
# ============================================================

class DemoTV:
    """Stand-in with the same interface so the UI can be tried without a TV."""

    def __init__(self, host, client_key="", manifest="", name="Demo TV"):
        self.host, self.client_key, self.alive = host, client_key or "", False
        self.manifest = manifest or "unsigned"

    def connect(self, on_status=None):
        time.sleep(0.5)
        if on_status:
            on_status("prompt")
        time.sleep(1.8)
        if on_status:
            on_status("registered")
        self.alive = True
        self.client_key = self.client_key or "demo-key"
        return self.client_key

    def is_alive(self):
        return self.alive

    is_connected = is_alive

    def disconnect(self):
        self.alive = False

    def get_apps(self):
        titles = ("YouTube Netflix Prime_Video Disney+ Apple_TV Spotify Live_TV Web_Browser "
                  "LG_Content_Store Settings HDMI_1 HDMI_2 HDMI_3 Photos Music Gallery "
                  "Screen_Share Hulu Max Twitch Plex Kodi Crunchyroll Tubi Pluto_TV "
                  "Sports Weather News Home_Hub").split()
        return [{"id": "demo." + t.lower(), "title": t.replace("_", " ")} for t in titles]

    def launch_app(self, app_ids):
        print("[DEMO] launch", app_ids)

    def power_off(self):
        print("[DEMO] power off")
        self.alive = False

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args, **kw: print("[DEMO]", name, *args)