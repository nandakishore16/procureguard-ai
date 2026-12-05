"""Optional Gemini structured-output adapter.

The deterministic agents do not need Gemini. When a caller explicitly requests the
model path and credentials are configured, this adapter requests a Pydantic response
schema and returns only reported token usage. Tests inject a fake extractor and never
call the network.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

from pydantic import BaseModel

from procureguard.config import Settings
from procureguard.core.errors import ModelNotConfiguredError
from procureguard.schemas.common import StrictModel


class ModelExtractionResult(StrictModel):
    """Structured model output with reported usage only."""

    payload: dict[str, Any]
    model: str
    prompt_version: str
    input_tokens: int | None = None
    output_tokens: int | None = None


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


class GeminiStructuredExtractor:
    """google-genai structured-output adapter built from central settings."""

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._settings = settings
        if client is not None:
            self._client = client
            return
        if not settings.gemini_configured:
            raise ModelNotConfiguredError(
                "Gemini is not configured; set GEMINI_API_KEY to use the model path.",
                details={"model": settings.gemini_model},
            )
        try:
            from google import genai
        except ImportError as exc:  # pragma: no cover - dependency is declared
            raise ModelNotConfiguredError("google-genai is not installed") from exc
        api_key = settings.gemini_api_key
        assert api_key is not None  # guarded by gemini_configured
        self._client = genai.Client(api_key=api_key.get_secret_value())

    def extract(
        self,
        *,
        prompt: str,
        schema: type[BaseModel],
        system_instruction: str,
        prompt_version: str,
    ) -> ModelExtractionResult:
        """Request JSON matching ``schema`` from the configured Gemini model."""
        from google.genai import types

        config = types.GenerateContentConfig(
            temperature=self._settings.gemini_temperature,
            max_output_tokens=self._settings.gemini_max_output_tokens,
            response_mime_type="application/json",
            response_schema=schema,
            system_instruction=system_instruction,
        )
        response = self._client.models.generate_content(
            model=self._settings.gemini_model,
            contents=prompt,
            config=config,
        )
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, BaseModel):
            payload = parsed.model_dump(mode="json")
        elif isinstance(parsed, dict):
            payload = parsed
        else:
            text = getattr(response, "text", None)
            if not text:
                raise ValueError("model returned no structured output")
            payload = json.loads(text)

        usage = getattr(response, "usage_metadata", None)
        return ModelExtractionResult(
            payload=payload,
            model=self._settings.gemini_model,
            prompt_version=prompt_version,
            input_tokens=getattr(usage, "prompt_token_count", None) if usage else None,
            output_tokens=getattr(usage, "candidates_token_count", None) if usage else None,
        )
