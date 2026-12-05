"""Contract tests for shared schemas and deterministic confidence."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from procureguard.core.errors import ErrorCode, EvidenceValidationError
from procureguard.schemas.common import SCHEMA_VERSION, AgentName, AgentStatus, ValidationOutcome
from procureguard.schemas.confidence import (
    WEIGHTS,
    Confidence,
    ConfidenceComponents,
    compute_score,
    model_signal_to_extraction_confidence,
)
from procureguard.schemas.envelope import AgentRequest, AgentResult, ErrorEnvelope
from procureguard.schemas.evidence import EvidenceRef
from procureguard.schemas.procurement import QuoteLineItem
from procureguard.schemas.telemetry import Telemetry
from procureguard.services.confidence import build_confidence
from procureguard.services.evidence import EvidenceLedger
from tests.helpers import make_pack, make_request


def test_confidence_weights_sum_to_one() -> None:
    assert sum(WEIGHTS.values()) == pytest.approx(1.0)


def test_confidence_score_is_weighted_and_deterministic() -> None:
    components = ConfidenceComponents(
        source_completeness=0.8,
        extraction_confidence=0.6,
        rule_coverage=0.4,
        cross_source_consistency=0.2,
    )
    expected = 0.30 * 0.8 + 0.25 * 0.6 + 0.25 * 0.4 + 0.20 * 0.2
    assert compute_score(components) == pytest.approx(expected)
    assert compute_score(components) == compute_score(components)


def test_confidence_rejects_score_that_does_not_match_components() -> None:
    components = ConfidenceComponents(
        source_completeness=1.0,
        extraction_confidence=1.0,
        rule_coverage=1.0,
        cross_source_consistency=1.0,
    )
    with pytest.raises(ValidationError, match="does not match"):
        Confidence(score=0.5, components=components, rationale="tampered")


def test_model_signal_cannot_raise_extraction_confidence() -> None:
    assert model_signal_to_extraction_confidence(0.99, 0.5) == 0.5
    assert model_signal_to_extraction_confidence(0.1, 0.5) == 0.1
    assert model_signal_to_extraction_confidence(None, 0.5) == 0.5
    assert model_signal_to_extraction_confidence(2.0, 1.0) == 1.0


def test_build_confidence_clamps_components_and_records_rationale() -> None:
    confidence = build_confidence(
        source_completeness=2.0,
        extraction_quality=-1.0,
        rule_coverage=0.5,
        cross_source_consistency=0.5,
        model_signal=1.0,
    )
    assert confidence.components.source_completeness == 1.0
    assert confidence.components.extraction_confidence == 0.0
    assert "weighted evidence score" in confidence.rationale.casefold()


def test_evidence_ref_requires_at_least_one_locator() -> None:
    with pytest.raises(ValidationError, match="at least one locator"):
        EvidenceRef(evidence_id="ev:1", document_id="DOC-1")


def test_evidence_ref_accepts_page_locator() -> None:
    ref = EvidenceRef(evidence_id="ev:1", document_id="DOC-1", page=1)
    assert ref.page == 1


def test_strict_models_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        QuoteLineItem(
            line_id="L1",
            description="Thing",
            quantity=Decimal("1"),
            unit="ea",
            invented_field="value",
        )


def test_decimal_money_rejects_binary_float_loss_precision() -> None:
    line = QuoteLineItem(
        line_id="L1",
        description="Thing",
        quantity=Decimal("3"),
        unit="ea",
        unit_price=Decimal("0.10"),
    )
    assert line.unit_price * line.quantity == Decimal("0.30")


def test_request_rejects_unsupported_schema_version() -> None:
    pack = make_pack()
    with pytest.raises(ValidationError, match="unsupported schema_version"):
        AgentRequest(
            schema_version="9.9.9",
            run_id="run-1",
            agent_name=AgentName.BID_LEVELING,
            pack=pack,
        )


def test_request_records_utc_timestamp() -> None:
    request = make_request(make_pack())
    assert request.created_at.tzinfo is not None
    assert request.schema_version == SCHEMA_VERSION


def test_agent_result_rejects_completed_before_started() -> None:
    pack = make_pack()
    request = make_request(pack)
    with pytest.raises(ValidationError, match="completed_at cannot precede"):
        AgentResult(
            run_id=request.run_id,
            agent_name=AgentName.BID_LEVELING,
            agent_version="0.1.0",
            status=AgentStatus.OK,
            summary="bad timestamps",
            started_at=request.created_at.replace(year=2027),
            completed_at=request.created_at,
            telemetry=Telemetry(
                latency_ms=0.0,
                validation_outcome=ValidationOutcome.PASSED,
            ),
        )


def test_telemetry_rejects_tokens_without_model_calls() -> None:
    with pytest.raises(ValidationError, match="token usage cannot be present"):
        Telemetry(
            input_tokens=10,
            output_tokens=5,
            latency_ms=1.0,
            model_calls=0,
            validation_outcome=ValidationOutcome.PASSED,
        )


def test_telemetry_rejects_output_tokens_without_input_tokens() -> None:
    with pytest.raises(ValidationError, match="output_tokens requires input_tokens"):
        Telemetry(
            output_tokens=5,
            latency_ms=1.0,
            model_calls=1,
            validation_outcome=ValidationOutcome.PASSED,
        )


def test_error_envelope_uses_stable_error_code() -> None:
    envelope = ErrorEnvelope(
        error_code=ErrorCode.VALIDATION_ERROR,
        message="Request rejected.",
        run_id="run-1",
    )
    assert envelope.error_code == "validation_error"


def test_ledger_rejects_duplicate_evidence_records() -> None:
    pack = make_pack()
    record = pack.evidence[0]
    with pytest.raises(EvidenceValidationError) as excinfo:
        EvidenceLedger([record, record])
    assert excinfo.value.code == ErrorCode.DUPLICATE_EVIDENCE


def test_result_evidence_validation_rejects_dangling_id() -> None:
    from procureguard.schemas.common import FindingStatus
    from procureguard.schemas.findings import Finding
    from procureguard.services.confidence import build_confidence

    pack = make_pack()
    request = make_request(pack)
    dangling = Finding(
        finding_id="f:dangling",
        category="test",
        status=FindingStatus.UNKNOWN,
        statement="Cites evidence that was not supplied.",
        evidence_ids=["ev:not-supplied"],
        confidence=build_confidence(
            source_completeness=0.0,
            extraction_quality=0.0,
            rule_coverage=0.0,
            cross_source_consistency=0.0,
        ),
    )
    result = AgentResult(
        run_id=request.run_id,
        agent_name=AgentName.BID_LEVELING,
        agent_version="0.1.0",
        status=AgentStatus.OK,
        summary="valid envelope",
        started_at=request.created_at,
        completed_at=request.created_at,
        findings=[dangling],
        telemetry=Telemetry(
            latency_ms=0.0,
            validation_outcome=ValidationOutcome.PASSED,
        ),
    )
    with pytest.raises(EvidenceValidationError, match="not in the supplied pack"):
        result.validate_evidence(request.known_evidence_ids())
