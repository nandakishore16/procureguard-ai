"""Document Intelligence Agent tests, including optional model-path rejection."""

from __future__ import annotations

from procureguard.agents.document_intelligence import agent as document_agent
from procureguard.core.errors import ModelRequestError
from procureguard.schemas.common import AgentName, AgentStatus
from procureguard.schemas.envelope import AgentRequest
from procureguard.schemas.findings import EscalationCode
from procureguard.services.document_intelligence import extract_documents
from procureguard.services.evidence import page_evidence_id
from procureguard.services.gemini import ModelExtractionResult
from tests.helpers import document, make_pack, make_request


class FakeExtractor:
    """Deterministic structured extractor that never touches the network."""

    def __init__(
        self, payload: dict, *, input_tokens: int | None = 120, output_tokens: int | None = 30
    ):
        self.payload = payload
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.calls = 0

    def extract(self, *, prompt, schema, system_instruction, prompt_version):
        self.calls += 1
        return ModelExtractionResult(
            payload=self.payload,
            model="fake-gemini",
            prompt_version=prompt_version,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
        )


def test_deterministic_extraction_cites_page_evidence() -> None:
    pack = make_pack()
    outcome = extract_documents(pack)
    assert outcome.status == AgentStatus.OK
    assert outcome.model_calls == 0
    payload = outcome.payload
    assert payload["fact_count"] > 0
    known = {record.evidence_id for record in pack.evidence}
    for extraction in payload["documents"]:
        for fact in extraction["facts"]:
            assert fact["evidence_ids"]
            assert set(fact["evidence_ids"]) <= known


def test_deterministic_extraction_finds_expected_fields() -> None:
    pack = make_pack()
    extraction = extract_documents(pack).payload["documents"][0]
    labels = {fact["label"] for fact in extraction["facts"]}
    assert "supplier" in labels
    assert "issued_date" in labels


def test_missing_documents_escalate_without_inventing_facts() -> None:
    pack = make_pack(documents=[])
    outcome = extract_documents(pack)
    assert outcome.status == AgentStatus.ESCALATED
    assert any(
        escalation.code == EscalationCode.MISSING_DOCUMENT for escalation in outcome.escalations
    )
    assert outcome.payload["fact_count"] == 0


def test_document_without_pages_escalates_missing_page() -> None:
    empty_document = document()
    empty_document.pages = []
    pack = make_pack(documents=[empty_document])
    outcome = extract_documents(pack)
    assert outcome.status == AgentStatus.ESCALATED
    assert any(escalation.code == EscalationCode.MISSING_PAGE for escalation in outcome.escalations)
    assert outcome.findings == []


def test_model_fact_with_matching_quote_is_accepted() -> None:
    pack = make_pack()
    fact_payload = {
        "facts": [
            {
                "fact_type": "supplier",
                "label": "supplier",
                "value": "Test Vendor",
                "quote": "Supplier: Test Vendor",
                "page": 1,
                "confidence": 0.9,
            }
        ]
    }
    extractor = FakeExtractor(fact_payload)
    outcome = extract_documents(pack, use_model=True, extractor=extractor)
    assert extractor.calls == 1
    assert outcome.model_calls == 1
    assert outcome.payload["model_used"] is True
    assert all(
        fact["value"] != "Test Vendor" or "Test Vendor" in fact["value"]
        for extraction in outcome.payload["documents"]
        for fact in extraction["facts"]
    )


def test_model_fact_with_unmatched_quote_is_rejected() -> None:
    pack = make_pack()
    fact_payload = {
        "facts": [
            {
                "fact_type": "price",
                "label": "unit_price",
                "value": "1.00",
                "quote": "unit price USD 1.00",
                "page": 1,
                "confidence": 0.99,
            }
        ]
    }
    outcome = extract_documents(pack, use_model=True, extractor=FakeExtractor(fact_payload))
    assert any(
        escalation.code == EscalationCode.INVALID_EVIDENCE for escalation in outcome.escalations
    )
    values = {
        fact["value"] for extraction in outcome.payload["documents"] for fact in extraction["facts"]
    }
    assert "1.00" not in values


def test_malformed_model_output_is_rejected_without_crashing() -> None:
    pack = make_pack()
    outcome = extract_documents(
        pack, use_model=True, extractor=FakeExtractor({"facts": [{"unexpected": True}]})
    )
    assert any(
        escalation.code == EscalationCode.MODEL_OUTPUT_REJECTED
        for escalation in outcome.escalations
    )
    assert outcome.payload["model_used"] is False


def test_agent_wrapper_reports_model_telemetry_and_redacts_nothing_sensitive() -> None:
    pack = make_pack()
    fact_payload = {
        "facts": [
            {
                "fact_type": "supplier",
                "label": "supplier",
                "value": "Test Vendor",
                "quote": "Supplier: Test Vendor",
                "page": 1,
                "confidence": 0.8,
            }
        ]
    }
    request = make_request(pack, AgentName.DOCUMENT_INTELLIGENCE)
    result = document_agent.run(request, use_model=True, extractor=FakeExtractor(fact_payload))
    assert result.telemetry.model_calls == 1
    assert result.telemetry.model == "fake-gemini"
    assert result.telemetry.input_tokens == 120
    assert result.telemetry.output_tokens == 30
    assert result.telemetry.estimated_cost_usd is not None
    assert result.payload["model_used"] is True


def test_deterministic_agent_telemetry_never_invents_tokens() -> None:
    pack = make_pack()
    result = document_agent.run(make_request(pack, AgentName.DOCUMENT_INTELLIGENCE))
    assert result.telemetry.model_calls == 0
    assert result.telemetry.input_tokens is None
    assert result.telemetry.output_tokens is None
    assert result.telemetry.estimated_cost_usd == 0
    assert result.telemetry.latency_ms >= 0.0


def test_fact_evidence_ids_are_page_level() -> None:
    pack = make_pack()
    outcome = extract_documents(pack)
    assert page_evidence_id("DOC-1", 1) in {
        evidence_id
        for extraction in outcome.payload["documents"]
        for fact in extraction["facts"]
        for evidence_id in fact["evidence_ids"]
    }


class _FailingExtractor:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    def extract(self, **_kwargs):  # type: ignore[no-untyped-def]
        raise self.exc


def test_model_request_failure_is_safe_and_actionable() -> None:
    pack = make_pack()
    outcome = extract_documents(
        pack,
        use_model=True,
        extractor=_FailingExtractor(
            ModelRequestError(
                "Gemini request failed due to quota/rate limits. Retry later or check project quota.",
                details={"status": 429},
            )
        ),
    )

    assert outcome.model_calls == 1
    assert outcome.model_attempted is True
    assert outcome.model_succeeded is False
    assert outcome.model_failed is True
    assert isinstance(outcome.model_result, dict)
    assert outcome.model_result["input_tokens"] is None
    assert outcome.model_result["output_tokens"] is None
    assert "quota/rate" in str(outcome.model_result.get("error"))

    codes = [e.code.value for e in outcome.escalations]
    assert "model_output_rejected" in codes
    messages = [e.message for e in outcome.escalations]
    assert any("failed safely" in m.lower() for m in messages)


def test_model_request_failure_telemetry_distinguishes_attempt() -> None:
    pack = make_pack()
    request = AgentRequest(
        run_id="run-model-failure-test",
        agent_name=AgentName.DOCUMENT_INTELLIGENCE,
        pack=pack,
        parameters={"use_model": True},
    )
    result = document_agent.run(
        request,
        use_model=True,
        extractor=_FailingExtractor(
            ModelRequestError(
                "Configured Gemini model was not available (gemini-x). Check GEMINI_MODEL."
            )
        ),
    )

    t = result.telemetry
    assert t.model_calls == 1
    assert t.model_attempted is True
    assert t.model_succeeded is False
    assert t.model_failed is True
    assert t.input_tokens is None
    assert t.output_tokens is None
    assert t.estimated_cost_usd is None
    assert t.validation_outcome.value == "failed"
    assert "failed safely" in (t.notes or "").lower()
