"""Tiny HTTP helpers that only ever talk to this machine.

Every URL is checked to be a loopback address, and proxy settings are ignored,
so nothing this process sends can leave the Pi (systemd enforces the same rule
at the network level; this is the second lock on the door).
"""
import ipaddress
import json
import socket
import urllib.parse
import urllib.request

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def assert_local(url):
    host = urllib.parse.urlsplit(url).hostname or ""
    if host == "localhost":
        return url
    try:
        if ipaddress.ip_address(host).is_loopback:
            return url
    except ValueError:
        pass
    raise ValueError(f"Refusing non-local URL {url!r}: Jarvis only talks to this machine")


def _request(url, body=None, method=None, headers=None, raw=False):
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = body if raw else json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    return urllib.request.Request(assert_local(url), data=data, method=method, headers=hdrs)


def get_json(url, timeout=5, headers=None):
    with _opener.open(_request(url, headers=headers), timeout=timeout) as r:
        return json.load(r)


def send_json(url, body, method="POST", timeout=10, headers=None):
    with _opener.open(_request(url, body, method, headers), timeout=timeout) as r:
        data = r.read()
    return json.loads(data) if data else None


def post_for_bytes(url, body, timeout=30, headers=None):
    """POST JSON, return the raw response body (e.g. audio)."""
    with _opener.open(_request(url, body, "POST", headers), timeout=timeout) as r:
        return r.read()


def stream_json_lines(url, body, timeout=120, headers=None):
    """POST a JSON body and yield each JSON object of a newline-delimited reply."""
    with _opener.open(_request(url, body, "POST", headers), timeout=timeout) as r:
        for line in r:
            line = line.strip()
            if line:
                yield json.loads(line)


def reachable(url, timeout=2):
    parts = urllib.parse.urlsplit(assert_local(url))
    try:
        with socket.create_connection((parts.hostname, parts.port or 80), timeout=timeout):
            return True
    except OSError:
        return False
