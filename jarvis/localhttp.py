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


def get_json(url, timeout=5):
    with _opener.open(assert_local(url), timeout=timeout) as r:
        return json.load(r)


def send_json(url, body, method="POST", timeout=10):
    req = urllib.request.Request(
        assert_local(url), data=json.dumps(body).encode(), method=method,
        headers={"Content-Type": "application/json"})
    with _opener.open(req, timeout=timeout) as r:
        data = r.read()
    return json.loads(data) if data else None


def stream_json_lines(url, body, timeout=120):
    """POST a JSON body and yield each JSON object of a newline-delimited reply."""
    req = urllib.request.Request(
        assert_local(url), data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json"})
    with _opener.open(req, timeout=timeout) as r:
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
