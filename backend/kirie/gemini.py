"""Async Gemini-compatible HTTP client using httpx."""

from __future__ import annotations

import asyncio
import base64
import json
import mimetypes
import re
import time
from pathlib import Path
from typing import Any

import httpx


class GeminiError(RuntimeError):
    """Error raised when a Gemini-compatible API call fails."""

    def __init__(self, message: str, status_code: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


def _sanitize_text(text: str, api_key: str) -> str:
    """Ensure the API key never appears in error messages or logs."""
    if api_key and api_key in text:
        return text.replace(api_key, "[REDACTED]")
    return text


def _encode_image_part(image: Path | str | tuple[bytes, str]) -> dict[str, Any]:
    """Encode an image path or (bytes, mime_type) tuple into a Gemini inlineData part."""
    if isinstance(image, tuple):
        raw, mime = image
    else:
        path = Path(image)
        raw = path.read_bytes()
        guessed, _ = mimetypes.guess_type(str(path))
        if path.suffix.lower() == ".png":
            mime = "image/png"
        elif path.suffix.lower() in (".jpg", ".jpeg"):
            mime = "image/jpeg"
        elif path.suffix.lower() == ".webp":
            mime = "image/webp"
        else:
            mime = guessed or "image/png"
    return {
        "inlineData": {
            "mimeType": mime,
            "data": base64.b64encode(raw).decode("ascii"),
        }
    }


def _strip_json_fences(text: str) -> str:
    """Strip markdown ```json ... ``` fences if a compatible endpoint wraps JSON."""
    cleaned = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        return fence.group(1).strip()
    return cleaned


class GeminiClient:
    """Async client for Gemini-compatible REST endpoints.

    The API key is kept in memory only, sent exclusively via the `x-goog-api-key`
    header, and scrubbed from all error messages.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 300.0,
        connect_timeout: float = 15.0,
        max_attempts: int = 3,
        backoff_base: float = 2.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self._api_key = api_key
        self.max_attempts = max(1, max_attempts)
        self.backoff_base = backoff_base
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=connect_timeout),
            transport=transport,
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> GeminiClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }

    def _safe_error(self, message: str, status_code: int | None = None, retryable: bool = False) -> GeminiError:
        return GeminiError(_sanitize_text(message, self._api_key), status_code=status_code, retryable=retryable)

    async def _request_json(
        self,
        method: str,
        url: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> tuple[dict[str, Any], float]:
        last_error: GeminiError | None = None
        for attempt in range(self.max_attempts):
            t0 = time.monotonic()
            try:
                response = await self._client.request(
                    method,
                    url,
                    json=json_body,
                    params=params,
                    headers=self._headers(),
                )
            except httpx.TimeoutException as exc:
                last_error = self._safe_error(
                    f"Request timed out ({exc.__class__.__name__})",
                    retryable=True,
                )
            except httpx.HTTPError as exc:
                last_error = self._safe_error(
                    f"Network error: {exc.__class__.__name__}",
                    retryable=True,
                )
            else:
                elapsed = round(time.monotonic() - t0, 2)
                if 200 <= response.status_code < 300:
                    try:
                        return response.json(), elapsed
                    except ValueError as exc:
                        raise self._safe_error(f"Invalid JSON response from API: {exc}") from exc

                snippet = response.text[:500].strip()
                retryable = response.status_code == 429 or response.status_code >= 500
                if response.status_code in (401, 403):
                    msg = f"Authentication failed (HTTP {response.status_code}): check API key or permissions"
                    if snippet:
                        msg = f"{msg} — {snippet}"
                    raise self._safe_error(msg, status_code=response.status_code, retryable=False)

                last_error = self._safe_error(
                    f"API returned HTTP {response.status_code}: {snippet or response.reason_phrase}",
                    status_code=response.status_code,
                    retryable=retryable,
                )
                if not retryable:
                    raise last_error

            if attempt + 1 < self.max_attempts:
                delay = self.backoff_base * (2**attempt)
                if delay > 0:
                    await asyncio.sleep(delay)

        assert last_error is not None
        raise last_error

    async def list_models(self) -> list[str]:
        """List model IDs visible to the configured API key."""
        models: list[str] = []
        seen: set[str] = set()
        page_token: str | None = None
        for _ in range(10):
            params: dict[str, str] = {"pageSize": "100"}
            if page_token:
                params["pageToken"] = page_token
            data, _ = await self._request_json("GET", f"{self.base_url}/models", params=params)
            for item in data.get("models", []):
                raw_name = item.get("name") if isinstance(item, dict) else str(item)
                if not raw_name:
                    continue
                model_id = raw_name[7:] if raw_name.startswith("models/") else raw_name
                if model_id not in seen:
                    seen.add(model_id)
                    models.append(model_id)
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return models

    async def generate_json(
        self,
        model: str,
        prompt: str,
        images: list[Path | str | tuple[bytes, str]] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None, float]:
        """Call generateContent expecting a JSON response."""
        parts = [_encode_image_part(img) for img in (images or [])]
        parts.append({"text": prompt})
        body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        url = f"{self.base_url}/models/{model}:generateContent"
        data, elapsed = await self._request_json("POST", url, json_body=body)
        candidates = data.get("candidates") or []
        if not candidates:
            raise self._safe_error("Model returned no candidates for analysis")
        content_parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in content_parts if isinstance(p, dict) and not p.get("thought"))
        if not text.strip():
            raise self._safe_error("Model returned empty text for JSON analysis")
        try:
            parsed = json.loads(_strip_json_fences(text))
        except ValueError as exc:
            raise self._safe_error(f"Failed to parse model JSON output: {exc}") from exc
        if not isinstance(parsed, dict):
            raise self._safe_error("Model JSON output must be a JSON object")
        return parsed, data.get("usageMetadata"), elapsed

    async def generate_image(
        self,
        model: str,
        prompt: str,
        images: list[Path | str | tuple[bytes, str]] | None = None,
        *,
        aspect: str | None = None,
        size: str | None = None,
    ) -> tuple[bytes, dict[str, Any] | None, float]:
        """Call generateContent expecting an image response, retrying if no image part is returned."""
        parts = [_encode_image_part(img) for img in (images or [])]
        parts.append({"text": prompt})
        gen_cfg: dict[str, Any] = {"responseModalities": ["IMAGE"]}
        image_cfg: dict[str, Any] = {}
        if aspect:
            image_cfg["aspectRatio"] = aspect
        if size:
            image_cfg["imageSize"] = size
        if image_cfg:
            gen_cfg["imageConfig"] = image_cfg

        body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": gen_cfg,
        }
        url = f"{self.base_url}/models/{model}:generateContent"

        last_error: GeminiError | None = None
        for attempt in range(self.max_attempts):
            data, elapsed = await self._request_json("POST", url, json_body=body)
            img_bytes = _extract_first_image(data)
            if img_bytes is not None:
                return img_bytes, data.get("usageMetadata"), elapsed

            finishes = [c.get("finishReason") for c in data.get("candidates", []) if isinstance(c, dict)]
            texts = [
                p.get("text", "")
                for c in data.get("candidates", [])
                if isinstance(c, dict)
                for p in c.get("content", {}).get("parts", [])
                if isinstance(p, dict) and "text" in p
            ]
            last_error = self._safe_error(
                f"Model returned no image (finish={finishes}, text={' '.join(texts)[:200]})",
                retryable=True,
            )
            if attempt + 1 < self.max_attempts:
                delay = self.backoff_base * (2**attempt)
                if delay > 0:
                    await asyncio.sleep(delay)

        assert last_error is not None
        raise last_error


def _extract_first_image(data: dict[str, Any]) -> bytes | None:
    """Extract the first base64-encoded image from a generateContent payload."""
    for candidate in data.get("candidates", []):
        if not isinstance(candidate, dict):
            continue
        for part in candidate.get("content", {}).get("parts", []):
            if not isinstance(part, dict):
                continue
            inline = part.get("inlineData") or part.get("inline_data")
            if isinstance(inline, dict) and inline.get("data"):
                return base64.b64decode(inline["data"])
    return None
