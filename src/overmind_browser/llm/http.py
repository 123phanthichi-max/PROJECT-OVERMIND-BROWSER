"""Small stdlib HTTP transport; keeps this package dependency-free."""
from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .types import ProviderError


def post_json(provider: str, url: str, headers: Mapping[str, str],
              payload: Mapping[str, Any], timeout: float = 60.0) -> dict[str, Any]:
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    req = Request(url, data=body,
                  headers={"Content-Type": "application/json", "Accept": "application/json", **headers},
                  method="POST")
    try:
        with urlopen(req, timeout=timeout) as response:
            raw = response.read()
    except HTTPError as exc:
        retryable = exc.code in {408, 409, 425, 429} or exc.code >= 500
        raise ProviderError(provider, f"HTTP {exc.code}", status=exc.code,
                            retryable=retryable) from None
    except (URLError, TimeoutError, OSError):
        raise ProviderError(provider, "network error or timeout", retryable=True) from None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ProviderError(provider, "invalid JSON response") from None
    if not isinstance(data, dict):
        raise ProviderError(provider, "unexpected response shape")
    return data


def stream_json_lines(provider: str, url: str, headers: Mapping[str, str],
                     payload: Mapping[str, Any], timeout: float = 60.0) -> Iterator[str]:
    """Yield decoded SSE data lines from a streaming JSON POST."""
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    req = Request(url, data=body, headers={
        "Content-Type": "application/json", "Accept": "text/event-stream",
        "Cache-Control": "no-cache", **headers,
    }, method="POST")
    try:
        with urlopen(req, timeout=timeout) as response:
            content_type = response.headers.get("Content-Type", "")
            if "text/event-stream" not in content_type.lower():
                raise ProviderError(provider, "provider did not return an SSE stream")
            data_lines: list[str] = []
            total = 0
            for raw_line in response:
                total += len(raw_line)
                if total > 8 * 1024 * 1024:
                    raise ProviderError(provider, "stream exceeded the 8 MiB safety limit")
                line = raw_line.decode("utf-8", errors="strict").rstrip("\r\n")
                if not line:
                    if data_lines:
                        yield "\n".join(data_lines)
                        data_lines.clear()
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
            if data_lines:
                yield "\n".join(data_lines)
    except HTTPError as exc:
        retryable = exc.code in {408, 409, 425, 429} or exc.code >= 500
        raise ProviderError(provider, f"HTTP {exc.code}", status=exc.code,
                            retryable=retryable) from None
    except ProviderError:
        raise
    except (URLError, TimeoutError, OSError, UnicodeDecodeError):
        raise ProviderError(provider, "stream network error or timeout", retryable=True) from None
