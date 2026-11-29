"""Google Gemini API client (SRS §7.1, §8.2, FR-35, §6.8).

Wraps the ``google-generativeai`` SDK for structured agent analysis. All calls
are bounded by timeout, retries, and rate-limit handling (FR-35, §7.4). The
API key stays server-side (§8.2) and is never exposed to agents or the browser.

Agents never call this directly — the runner invokes it on their behalf and
injects the result into the investigation context (§6.3, §6.7). When the key
is not configured or a call fails, the system degrades gracefully to
deterministic analysis (§8.1).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

from app.config import get_settings
from app.logging_config import get_logger

logger = get_logger("incidentiq.gemini")

_MAX_RETRIES = 2
_TIMEOUT_SECONDS = 30
_RETRY_DELAY_SECONDS = 2.0


@dataclass(frozen=True)
class GeminiResponse:
    """Structured result from a Gemini call, with reproducibility metadata (§6.8)."""

    content: dict[str, Any]
    model: str
    prompt_template_version: str
    tokens_used: int | None = None
    finish_reason: str | None = None


class GeminiClient:
    """Thin wrapper over google-generativeai with bounded retries and timeouts."""

    def __init__(self) -> None:
        settings = get_settings()
        self._api_key = settings.gemini_api_key
        self._model_name = settings.gemini_model
        self._configured = settings.gemini_configured
        self._model = None

    @property
    def configured(self) -> bool:
        return self._configured

    def _get_model(self):
        if self._model is None:
            import google.generativeai as genai

            genai.configure(api_key=self._api_key)
            self._model = genai.GenerativeModel(self._model_name)
        return self._model

    def analyze(
        self,
        prompt: str,
        *,
        prompt_version: str = "1",
    ) -> GeminiResponse | None:
        """Call Gemini with a structured prompt, return parsed JSON or None.

        Returns ``None`` on any failure (rate limit, timeout, parse error) so
        the caller can fall back to deterministic analysis (§8.1).
        """
        if not self._configured:
            return None

        model = self._get_model()
        last_error: Exception | None = None

        for attempt in range(_MAX_RETRIES + 1):
            try:
                response = model.generate_content(
                    prompt,
                    generation_config={
                        "response_mime_type": "application/json",
                        "temperature": 0.2,
                        "max_output_tokens": 4096,
                    },
                    request_options={"timeout": _TIMEOUT_SECONDS},
                )

                text = response.text.strip()
                parsed = json.loads(text)

                tokens = None
                if hasattr(response, "usage_metadata") and response.usage_metadata:
                    meta = response.usage_metadata
                    tokens = getattr(meta, "total_token_count", None)

                finish = None
                if response.candidates:
                    finish = str(response.candidates[0].finish_reason)

                return GeminiResponse(
                    content=parsed,
                    model=self._model_name,
                    prompt_template_version=prompt_version,
                    tokens_used=tokens,
                    finish_reason=finish,
                )

            except json.JSONDecodeError as exc:
                logger.warning(
                    "Gemini returned non-JSON on attempt %d: %s", attempt + 1, exc
                )
                last_error = exc
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Gemini call failed on attempt %d: %s: %s",
                    attempt + 1,
                    type(exc).__name__,
                    exc,
                )
                last_error = exc

            if attempt < _MAX_RETRIES:
                time.sleep(_RETRY_DELAY_SECONDS * (attempt + 1))

        logger.error(
            "Gemini exhausted %d attempts; falling back to deterministic. Last error: %s",
            _MAX_RETRIES + 1,
            last_error,
        )
        return None


_client: GeminiClient | None = None


def get_gemini_client() -> GeminiClient:
    """Module-level singleton; lazy-initialized."""
    global _client
    if _client is None:
        _client = GeminiClient()
    return _client
