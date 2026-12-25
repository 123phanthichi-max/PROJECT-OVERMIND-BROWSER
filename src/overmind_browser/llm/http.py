"""Small stdlib HTTP transport; keeps this package dependency-free."""
from __future__ import annotations
import json
from typing import Any, Mapping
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
