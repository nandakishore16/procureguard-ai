"""Optional Gemini structured-output adapter.

The deterministic agents do not need Gemini. When a caller explicitly requests the
model path and credentials are configured, this adapter requests a Pydantic response
schema and returns only reported token usage. Tests inject a fake extractor and never
call the network.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

from google.genai import types
from pydantic import BaseModel

from procureguard.config import Settings
from procureguard.core.errors import ModelNotConfiguredError, ModelRequestError
from procureguard.schemas.common import StrictModel


class ModelExtractionResult(StrictModel):
    """Structured model output with reported usage only."""

    payload: dict[str, Any]
    model: str
    prompt_version: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class GeminiStructuredExtractor:
    """Thin google-genai wrapper that requests schema-constrained JSON."""

    def __init__(self, settings: Settings, *, client_factory: Any | None = None) -> None:
        self._settings = settings
        self._client_factory = client_factory or self._default_client_factory

    @staticmethod
    def _default_client_factory(*, api_key: str) -> Any:
        from google import genai

        return genai.Client(api_key=api_key)

    def extract(
        self,
        *,
        prompt: str,
        schema: type[BaseModel],
        system_instruction: str,
        prompt_version: str,
    ) -> ModelExtractionResult:
        """Call Gemini and parse structured JSON output."""
        if not self._settings.gemini_configured:
            raise ModelNotConfiguredError(
                "Gemini extraction was requested, but GEMINI_API_KEY is not configured."
            )
        api_key = (
            self._settings.gemini_api_key.get_secret_value()
            if self._settings.gemini_api_key
            else None
        )
        if not api_key:
            raise ModelNotConfiguredError("Gemini API key is missing.")

        client = self._client_factory(api_key=api_key)
        try:
            response = client.models.generate_content(
                model=self._settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=float(self._settings.gemini_temperature),
                    max_output_tokens=self._settings.gemini_max_output_tokens,
                    response_mime_type="application/json",
                    response_json_schema=schema.model_json_schema(),
                    system_instruction=system_instruction,
                ),
            )
        except Exception as exc:  # SDK/network/provider errors -> safe actionable message
            raise self._request_error(exc) from exc

        raw_text = _response_text(response)
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ModelRequestError(
                "Gemini returned a non-JSON response that could not be parsed.",
                details={"model": self._settings.gemini_model, "error_type": type(exc).__name__},
            ) from exc
        try:
            parsed = schema.model_validate(payload)
        except Exception as exc:
            from procureguard.core.errors import ModelOutputInvalidError

            raise ModelOutputInvalidError(
                "Gemini returned JSON that did not match the required schema."
            ) from exc
        usage = response.usage_metadata
        return ModelExtractionResult(
            payload=parsed.model_dump(mode="json"),
            model=self._settings.gemini_model,
            prompt_version=prompt_version,
            input_tokens=getattr(usage, "prompt_token_count", None),
            output_tokens=getattr(usage, "candidates_token_count", None),
        )

    def _request_error(self, exc: Exception) -> ModelRequestError:
        """Map provider/SDK exceptions to a safe, actionable error (no secrets)."""
        status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        message = str(exc)
        lower = message.lower()
        if "api key" in lower or "permission" in lower or "unauth" in lower:
            safe = "Gemini request was rejected due to authentication/permission. Check GEMINI_API_KEY and project access."
        elif "quota" in lower or "rate" in lower or "resource_exhausted" in lower or status == 429:
            safe = "Gemini request failed due to quota/rate limits. Retry later or check project quota."
        elif ("not found" in lower and "model" in lower) or status == 404:
            safe = f"Configured Gemini model was not available ({self._settings.gemini_model}). Check GEMINI_MODEL."
        elif "invalid" in lower or status == 400:
            safe = f"Gemini request was rejected as invalid by the provider (HTTP {status or 400}). Check model/request compatibility."
        elif "timeout" in lower or "deadline" in lower:
            safe = (
                "Gemini request timed out. Check network access or increase GEMINI_TIMEOUT_SECONDS."
            )
        else:
            safe = f"Gemini request failed ({type(exc).__name__}). Check model configuration and provider availability."
        return ModelRequestError(
            safe,
            details={
                "model": self._settings.gemini_model,
                "error_type": type(exc).__name__,
                "status": status,
            },
        )


def _response_text(response: Any) -> str:
    """Return the best-effort text payload from a Gemini response."""
    text = getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        return text
    candidates = getattr(response, "candidates", None) or []
    for candidate in candidates:
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            part_text = getattr(part, "text", None)
            if isinstance(part_text, str) and part_text.strip():
                return part_text
    return "{}"


class StructuredExtractor(Protocol):
    """Protocol implemented by the Gemini adapter and deterministic test fakes."""

    def extract(
        self,
        *,
        prompt: str,
        schema: type[BaseModel],
        system_instruction: str,
        prompt_version: str,
    ) -> ModelExtractionResult:
        """Return structured data matching the requested schema."""
