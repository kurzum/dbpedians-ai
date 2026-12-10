"""Fetch public RDF with a bounded, credential-free HTTP client."""
import http.client
import ipaddress
import socket
import time
from urllib.parse import urldefrag, urljoin, urlsplit

from .registry import web_url

MAX_BYTES = 1_000_000
TIMEOUT = 15
REDIRECTS = {301, 302, 303, 307, 308}


def public_addresses(host: str, port: int):
    routes = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not routes or any(not ipaddress.ip_address(route[4][0]).is_global
                         or ipaddress.ip_address(route[4][0]).is_multicast for route in routes):
        raise ValueError("Profile fetch requires a public destination")
    return list(dict.fromkeys(route[4][0] for route in routes))


def fetch(url: str) -> tuple[bytes, str, str]:
    deadline = time.monotonic() + TIMEOUT
    current = urldefrag(url)[0]
    for _ in range(5):
        if not web_url(current):
            raise ValueError("Invalid profile or redirect URL")
        u = urlsplit(current)
        port = u.port or (443 if u.scheme == "https" else 80)
        addresses = public_addresses(u.hostname, port)
        cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        conn = cls(u.hostname, port, timeout=remaining(deadline))
        # Pin the TCP address to what was checked; retain hostname for TLS and Host.
        def connect(_address, _timeout, source_address=None):
            error = None
            for address in addresses:
                try:
                    return socket.create_connection((address, port), remaining(deadline), source_address)
                except OSError as exc:
                    error = exc
            raise error
        conn._create_connection = connect
        try:
            target = (u.path or "/") + ("?" + u.query if u.query else "")
            conn.request("GET", target, headers={
                "User-Agent": "DBpedians/0.1",
                "Accept": "application/ld+json, text/turtle, application/n-triples, application/rdf+xml, application/json;q=0.8",
                "Accept-Encoding": "identity",
            })
            response = conn.getresponse()
            if response.status in REDIRECTS:
                location = response.getheader("Location")
                if not location:
                    raise ValueError("Redirect without Location")
                new = urldefrag(urljoin(current, location))[0]
                if u.scheme == "https" and urlsplit(new).scheme != "https":
                    raise ValueError("An HTTPS source redirected to a non-HTTPS URL")
                current = new
                continue
            if response.status != 200:
                raise ValueError(f"HTTP {response.status}")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("Unsupported content encoding")
            length = response.getheader("Content-Length")
            if length and int(length) > MAX_BYTES:
                raise ValueError("RDF document exceeds the size limit")
            chunks = bytearray()
            while True:
                remaining(deadline)
                chunk = response.read1(min(8192, MAX_BYTES + 1 - len(chunks)))
                if not chunk:
                    break
                chunks.extend(chunk)
                if len(chunks) > MAX_BYTES:
                    raise ValueError("RDF document exceeds the size limit")
            return bytes(chunks), current, response.getheader("Content-Type", "")
        finally:
            conn.close()
    raise ValueError("Too many redirects")


def remaining(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("Profile request exceeded the time limit")
    return left
