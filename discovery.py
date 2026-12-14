"""Find LG webOS TVs on the local network.

Three independent methods run in parallel and are merged by IP address:

  1. SSDP / UPnP   - the same multicast query the LG ThinQ / Connect apps use.
                     Gives the friendly name and model.      (no dependencies)
  2. mDNS          - the `_webos-second-screen._tcp` Bonjour service.
                     (needs the optional `zeroconf` package)
  3. Port probe    - checks every host on your /24 for the webOS control ports
                     (3000 / 3001). Catches TVs that ignore multicast; those are
                     reported as "possible" until SSDP/mDNS confirms them.

Each device is a dict:
    {"ip", "name", "model", "confirmed", "sources"}
"""

import re
import socket
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

LG_PORTS = (3001, 3000)
SSDP_ADDR = ("239.255.255.250", 1900)
SSDP_TARGETS = (
    "urn:lge-com:service:webos-second-screen:1",
    "urn:schemas-upnp-org:device:MediaRenderer:1",
)
MDNS_TYPE = "_webos-second-screen._tcp.local."
GENERIC_NAME = "Possible LG TV"
_LG_RE = re.compile(r"\bLG\b|\bLGE\b|webos", re.I)


# ============================================================
# NETWORK HELPERS
# ============================================================

def local_ipv4_addresses():
    """This computer's usable IPv4 addresses, default-route address first."""
    found = []

    def add(ip):
        if ip and not ip.startswith(("127.", "169.254.", "0.")) and ip not in found:
            found.append(ip)

    try:  # no packet is sent: this just asks the OS which interface it would use
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(info[4][0])
    except Exception:
        pass
    return found


def _prefix(ip):
    return ".".join(ip.split(".")[:3])


# ============================================================
# DEVICE REGISTRY (merge results from all methods)
# ============================================================

class _Registry:
    def __init__(self, on_found):
        self._devices = {}
        self._lock = threading.Lock()
        self._on_found = on_found

    def add(self, ip, source, name=None, model=None, confirmed=False):
        with self._lock:
            old = self._devices.get(ip)
            dev = dict(old) if old else {
                "ip": ip, "name": GENERIC_NAME, "model": "",
                "confirmed": False, "sources": []}
            # SSDP's friendlyName is the best label; mDNS/port only replace the generic one.
            if name and (dev["name"] == GENERIC_NAME or source == "ssdp"):
                dev["name"] = name
            if model:
                dev["model"] = model
            dev["confirmed"] = dev["confirmed"] or confirmed
            if source not in dev["sources"]:
                dev["sources"] = dev["sources"] + [source]
            if dev == old:
                return
            self._devices[ip] = dev
            snapshot = dict(dev)
        if self._on_found:
            try:
                self._on_found(snapshot)
            except Exception as exc:
                print("[DISCOVERY CALLBACK]", type(exc).__name__, exc)

    def result(self):
        with self._lock:
            devs = list(self._devices.values())
        devs.sort(key=lambda d: (not d["confirmed"], tuple(int(p) for p in d["ip"].split("."))))
        return devs


# ============================================================
# 1) SSDP / UPnP
# ============================================================

def parse_ssdp_response(data):
    """Parse an SSDP HTTP-over-UDP reply into a lower-cased header dict."""
    headers = {}
    try:
        text = data.decode("utf-8", "ignore")
    except Exception:
        return headers
    for line in text.split("\r\n")[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return headers


def fetch_upnp_info(location, timeout=1.8):
    """Read friendlyName / modelName / manufacturer from a UPnP description."""
    try:
        with urllib.request.urlopen(location, timeout=timeout) as resp:
            xml = resp.read(65536).decode("utf-8", "ignore")
    except Exception:
        return {}

    def tag(name):
        m = re.search(r"<%s>(.*?)</%s>" % (name, name), xml, re.S | re.I)
        return m.group(1).strip() if m else ""

    return {
        "name": tag("friendlyName"),
        "model": tag("modelName") or tag("modelNumber"),
        "manufacturer": tag("manufacturer"),
    }


def clean_name(name):
    name = re.sub(r"^\s*\[LG\]\s*", "", name or "", flags=re.I).strip()
    return name or "LG TV"


def _ssdp_from_interface(local_ip, wait, emit, stop):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(local_ip))
        sock.bind((local_ip, 0))
        sock.settimeout(0.3)
        for _ in range(2):
            for st in SSDP_TARGETS:
                msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
                       'MAN: "ssdp:discover"\r\nMX: 2\r\nST: %s\r\n\r\n' % st)
                try:
                    sock.sendto(msg.encode(), SSDP_ADDR)
                except OSError:
                    pass
            time.sleep(0.15)
        end = time.time() + wait
        seen = set()
        while time.time() < end and not stop.is_set():
            try:
                data, (ip, _port) = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            headers = parse_ssdp_response(data)
            key = (ip, headers.get("location", ""))
            if key in seen:
                continue
            seen.add(key)
            threading.Thread(target=_handle_ssdp, args=(ip, headers, emit),
                             daemon=True).start()
    finally:
        sock.close()


def _handle_ssdp(ip, headers, emit):
    blob = " ".join(headers.get(k, "") for k in ("st", "usn", "server"))
    is_lg = "webos-second-screen" in blob.lower() or bool(_LG_RE.search(blob))
    info = fetch_upnp_info(headers["location"]) if headers.get("location") else {}
    if not is_lg:
        is_lg = bool(_LG_RE.search(" ".join(info.values())))
    if is_lg:
        emit(ip, "ssdp", name=clean_name(info.get("name")),
             model=info.get("model", ""), confirmed=True)


# ============================================================
# 2) mDNS (optional dependency)
# ============================================================

def _mdns_browse(wait, emit, stop, warn):
    try:
        from zeroconf import ServiceBrowser, ServiceStateChange, Zeroconf
    except ImportError:
        warn("Install 'zeroconf' for better TV detection:  python -m pip install zeroconf")
        return
    zc = browser = None
    try:
        zc = Zeroconf()

        def resolve(service_type, name):
            try:
                info = zc.get_service_info(service_type, name, timeout=2000)
                if not info:
                    return
                addrs = info.parsed_addresses()
                if not addrs:
                    return
                label = name[: -len("." + service_type)] if name.endswith(service_type) else name
                emit(addrs[0], "mdns", name=clean_name(label), confirmed=True)
            except Exception as exc:
                print("[DISCOVERY mDNS]", type(exc).__name__, exc)

        def on_change(zeroconf, service_type, name, state_change):
            if state_change in (ServiceStateChange.Added, ServiceStateChange.Updated):
                threading.Thread(target=resolve, args=(service_type, name),
                                 daemon=True).start()

        browser = ServiceBrowser(zc, MDNS_TYPE, handlers=[on_change])
        end = time.time() + wait
        while time.time() < end and not stop.is_set():
            time.sleep(0.1)
    except Exception as exc:
        print("[DISCOVERY mDNS]", type(exc).__name__, exc)
    finally:
        for closer in (getattr(browser, "cancel", None), getattr(zc, "close", None)):
            try:
                if closer:
                    closer()
            except Exception:
                pass


# ============================================================
# 3) PORT PROBE
# ============================================================

def port_probe(hosts, emit, stop, timeout=0.45, ports=LG_PORTS, workers=96):
    """TCP-probe the webOS control ports on each host."""

    def check(ip):
        if stop.is_set():
            return
        for port in ports:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(timeout)
            try:
                if s.connect_ex((ip, port)) == 0:
                    emit(ip, "port", confirmed=False)
                    return
            except OSError:
                pass
            finally:
                s.close()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(check, hosts))


# ============================================================
# PUBLIC API
# ============================================================

def discover(on_found=None, timeout=6.0, stop=None, on_warn=None):
    """Scan the network. Blocks until done (or `stop` is set).

    on_found(device)  - called as soon as a TV is seen or its info improves
    on_warn(message)  - called with human-readable problems (e.g. zeroconf missing)
    Returns the final list of devices (confirmed first).
    """
    stop = stop or threading.Event()
    warn = on_warn or (lambda m: print("[DISCOVERY]", m))
    registry = _Registry(on_found)
    ips = local_ipv4_addresses()
    if not ips:
        warn("No network connection found on this computer.")
        return []

    threads = []

    def run(target, *args):
        t = threading.Thread(target=target, args=args, daemon=True)
        t.start()
        threads.append(t)

    for ip in ips[:3]:
        run(_ssdp_from_interface, ip, min(timeout, 4.5), registry.add, stop)
    run(_mdns_browse, min(timeout, 5.0), registry.add, stop, warn)

    own = set(ips)
    hosts = []
    for prefix in list(dict.fromkeys(_prefix(i) for i in ips))[:2]:
        hosts += [h for h in ("%s.%d" % (prefix, n) for n in range(1, 255)) if h not in own]
    run(port_probe, hosts, registry.add, stop)

    deadline = time.time() + timeout + 2
    for t in threads:
        t.join(max(0.1, deadline - time.time()))
    return registry.result()


def demo_discover(on_found=None, timeout=6.0, stop=None, on_warn=None):
    """Fake results for `main.py --demo` (no TV needed)."""
    fake = [
        (1.2, {"ip": "192.168.1.42", "name": "Living Room OLED", "model": "OLED55C3PUA",
               "confirmed": True, "sources": ["ssdp", "mdns"]}),
        (2.4, {"ip": "192.168.1.57", "name": "Bedroom TV", "model": "43UR8000",
               "confirmed": True, "sources": ["ssdp"]}),
        (3.4, {"ip": "192.168.1.88", "name": GENERIC_NAME, "model": "",
               "confirmed": False, "sources": ["port"]}),
    ]
    t0 = time.time()
    out = []
    for at, dev in fake:
        while time.time() - t0 < at:
            if stop is not None and stop.is_set():
                return out
            time.sleep(0.05)
        out.append(dev)
        if on_found:
            on_found(dict(dev))
    time.sleep(0.6)
    return out


if __name__ == "__main__":
    print("Scanning...")
    for d in discover(lambda d: print("  found:", d), timeout=6):
        print(d)
