"""OpenAI-compatible chat client on stdlib urllib (FR-005, FT-3).

Covers local Ollama (/v1) and external APIs alike — one code path.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger(__name__)

REQUEST_TIMEOUT_SEC = 300
MAX_RETRIES = 3  # retries on transport/5xx failures
RETRY_DELAY_SEC = 10.0  # * attempt number; acp respawn needs a beat


class SummarizeError(RuntimeError):
    """Clean user-facing LLM failure."""


def chat_complete(
    base_url: str,
    api_key: str | None,
    model: str,
    messages: list[dict[str, str]],
    timeout: int = REQUEST_TIMEOUT_SEC,
    retries: int = MAX_RETRIES,
) -> str:
    """POST {base}/chat/completions; returns the assistant message text."""
    if not model:
        raise SummarizeError("LLM_MODEL is not set")
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps(
        {"model": model, "messages": messages, "temperature": 0.3}
    ).encode()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data: dict[str, Any] = json.loads(resp.read().decode())
            return data["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode()[:200]
            except Exception:
                pass
            last_error = SummarizeError(f"LLM HTTP {exc.code}: {detail}")
            if exc.code < 500 or attempt == retries:
                raise last_error from exc
            # 5xx (e.g. acp crash+respawn): pause before retrying
            time.sleep(RETRY_DELAY_SEC * (attempt + 1))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = SummarizeError(f"LLM request failed: {exc}")
            if attempt == retries:
                raise last_error from exc
            time.sleep(RETRY_DELAY_SEC * (attempt + 1))
        except (KeyError, IndexError, json.JSONDecodeError) as exc:
            raise SummarizeError(f"unexpected LLM response: {exc}") from exc
        log.warning("LLM attempt %d failed: %s", attempt + 1, last_error)
    raise last_error or SummarizeError("LLM request failed")
