from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunsplit

_BLOCKED_HOSTS = {"localhost", "localhost.localdomain", "metadata.google.internal", "metadata", "instance-data"}
_SENSITIVE_QUERY_KEYS = {
    "token",
    "accesstoken",
    "refreshtoken",
    "idtoken",
    "apikey",
    "accesskey",
    "clientsecret",
    "secret",
    "signature",
    "jwt",
    "bearer",
    "privatekey",
    "authcode",
    "authtoken",
    "password",
    "passwd",
    "passcode",
    "otp",
    "2fa",
    "auth",
    "authorization",
    "session",
    "sessionid",
    "sid",
    "csrftoken",
    "credential",
    "cvv",
    "cvc",
    "card",
    "cardnumber",
    "creditcard",
    "paymenttoken",
}
_URL_TEXT_RE = re.compile(r"https?://[^\s<>\]\)\"']+", re.IGNORECASE)


def _is_sensitive_query_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    return normalized in _SENSITIVE_QUERY_KEYS


def has_sensitive_url_data(url: str) -> bool:
    try:
        parsed = urlsplit(url.strip())
        if parsed.username or parsed.password:
            return True
        return any(
            _is_sensitive_query_key(key)
            for key, _value in parse_qsl(parsed.query, keep_blank_values=True)
            + parse_qsl(parsed.fragment.lstrip("?"), keep_blank_values=True)
        )
    except ValueError:
        return True


def redact_sensitive_urls(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        value = match.group(0)
        candidate = value.rstrip(".,;:!?")
        suffix = value[len(candidate) :]
        try:
            parsed = urlsplit(candidate)
            if not has_sensitive_url_data(candidate):
                return value
            host = parsed.hostname or ""
            if not host:
                return "[redacted URL]" + suffix
            netloc = f"[{host}]" if ":" in host else host
            if parsed.port:
                netloc = f"{netloc}:{parsed.port}"
            query = urlencode(
                [
                    (key, item)
                    for key, item in parse_qsl(parsed.query, keep_blank_values=True)
                    if not _is_sensitive_query_key(key)
                ]
            )
            return urlunsplit((parsed.scheme, netloc, parsed.path, query, "")) + suffix
        except ValueError:
            return "[redacted URL]" + suffix

    return _URL_TEXT_RE.sub(replace, text or "")


def _is_blocked_ip(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host.strip("[]").strip("."))
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip == ipaddress.ip_address("::1")


def is_public_http_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return False
    host = parsed.hostname.lower().rstrip(".")
    if host in _BLOCKED_HOSTS or host.endswith(".local") or host.endswith(".internal") or host.endswith(".localhost"):
        return False
    if _is_blocked_ip(host):
        return False
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return False
    for info in infos:
        address = info[4][0]
        if _is_blocked_ip(address):
            return False
    return True


def assert_public_http_url(url: str) -> str:
    if not is_public_http_url(url):
        raise ValueError("URL is not a public http(s) URL")
    return url.strip()
