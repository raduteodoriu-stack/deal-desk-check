"""Tiny JSON-over-HTTPS helper on the standard library (no new dependency).

Maps failures to ProviderError: 429, 5xx and timeouts are retryable; anything else
(401 bad key, 400 bad request, connection refused) is not. Error messages never
include request headers, so an API key can't leak into a log or a traceback.
"""
from __future__ import annotations

import json
import socket
import ssl
import time
import urllib.error
import urllib.request
from typing import Any

from .base import ProviderError


def post_json(url: str, body: dict[str, Any], headers: dict[str, str], timeout: float) -> tuple[dict[str, Any], int]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json", **headers})
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        retryable = exc.code == 429 or exc.code >= 500
        detail = exc.read()[:300].decode("utf-8", "replace") if exc.fp else ""
        raise ProviderError(f"HTTP {exc.code} from {url}: {detail}", retryable=retryable, status=exc.code) from None
    except (socket.timeout, TimeoutError):
        raise ProviderError(f"timeout after {timeout:.0f}s calling {url}", retryable=True) from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise ProviderError(f"timeout after {timeout:.0f}s calling {url}", retryable=True) from None
        if isinstance(exc.reason, ssl.SSLCertVerificationError):
            raise ProviderError(f"TLS certificate check failed for {url}: this Python can't find root certificates. "
                                "Use a Homebrew or python.org Python (for python.org, run its "
                                "'Install Certificates.command' once)", retryable=False) from None
        raise ProviderError(f"cannot reach {url}: {exc.reason}", retryable=False) from None
    return payload, int((time.monotonic() - started) * 1000)
