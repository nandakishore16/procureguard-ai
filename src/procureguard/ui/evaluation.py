"""Reproducible evaluation scenarios for the UI/report.

Runs actual deterministic services/workflow on synthetic and constructed cases.
No benchmark scores are fabricated.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from procureguard.schemas.procurement import ProcurementPackInput
from procureguard.services.dataset import load_synthetic_pack
from procureguard.services.evidence import EvidenceLedger, normalize_pack
from procureguard.services.workflow import run_workflow


@dataclass
class ScenarioResult:
    name: str
    passed: bool
    details: str
    status: str
    recommendation: str | None = None
    recommended_supplier_id: str | None = None
    escalation_count: int = 0
    blocking_escalation_count: int = 0


def _base_unseen_pack() -> dict[str, Any]:
    return {
        "pack_id": "eval-unseen",
        "title": "Evaluation Unseen Pack",
        "synthetic": True,
        "currency": "USD",
        "rfq": {
            "rfq_id": "RFQ-E",
            "project_name": "Eval",
            "issued_date": "2026-01-01",
            "required_on_site_date": "2026-03-01",
            "currency": "USD",
            "line_items": [{"line_id": "L1", "description": "UPS", "quantity": "1", "unit": "ea"}],
        },
        "quotations": [
            {
                "quotation_id": "Q-A",
                "supplier_id": "SUP-A",
                "supplier_name": "Alpha",
                "currency": "USD",
                "delivery_weeks": 4,
                "line_items": [
                    {
                        "line_id": "L1",
                        "description": "UPS",
                        "quantity": "1",
                        "unit": "ea",
                        "unit_price": "100.00",
                    }
                ],
            },
            {
                "quotation_id": "Q-B",
                "supplier_id": "SUP-B",
                "supplier_name": "Beta",
                "currency": "USD",
                "delivery_weeks": 4,
                "line_items": [
                    {
                        "line_id": "L1",
                        "description": "UPS",
                        "quantity": "1",
                        "unit": "ea",
                        "unit_price": "120.00",
                    }
                ],
            },
        ],
        "technical_requirements": [
            {
                "requirement_id": "R1",
                "category": "rating",
                "statement": "Rating >= 500",
                "expected_value": "500",
                "unit": "kVA",
                "mandatory": True,
            }
        ],
        "submittals": [
            {
                "submittal_id": "S-A",
                "supplier_id": "SUP-A",
                "quotation_id": "Q-A",
                "items": [
                    {
                        "requirement_id": "R1",
                        "offered_value": "500",
                        "unit": "kVA",
                        "documentation_attached": True,
                    }
                ],
            },
            {
                "submittal_id": "S-B",
                "supplier_id": "SUP-B",
                "quotation_id": "Q-B",
                "items": [
                    {
                        "requirement_id": "R1",
                        "offered_value": "500",
                        "unit": "kVA",
                        "documentation_attached": True,
                    }
                ],
            },
        ],
        "schedule": {
            "schedule_id": "SCH-E",
            "project_finish_target": "2026-06-01",
            "tasks": [
                {
                    "task_id": "T1",
                    "name": "Install UPS",
                    "required_on_site_date": "2026-03-01",
                    "requires_equipment": True,
                }
            ],
        },
    }


def _run_pack(name: str, pack_input: dict[str, Any], run_id: str) -> tuple[ScenarioResult, Any]:
    pack = normalize_pack(ProcurementPackInput.model_validate(pack_input))
    result = run_workflow(pack, run_id=run_id)
    gov = result.payload.get("governance", {})
    blocking = [e for e in result.escalations if e.blocking]
    # evidence integrity check
    EvidenceLedger(pack.evidence).validate_result(result)
    sr = ScenarioResult(
        name=name,
        passed=True,
        details="completed",
        status=result.status.value,
        recommendation=gov.get("recommendation"),
        recommended_supplier_id=gov.get("recommended_supplier_id"),
        escalation_count=len(result.escalations),
        blocking_escalation_count=len(blocking),
    )
    return sr, result


def run_evaluation_suite() -> dict[str, Any]:
    """Execute real deterministic scenarios and return structured results."""
    scenarios: list[dict[str, Any]] = []

    # 1. Normal synthetic assessment
    pack = load_synthetic_pack()
    result = run_workflow(pack, run_id="eval-synthetic")
    gov = result.payload.get("governance", {})
    EvidenceLedger(pack.evidence).validate_result(result)
    passed = (
        gov.get("recommendation") == "recommend_for_review"
        and gov.get("recommended_supplier_id") == "SUP-COBALT"
        and gov.get("human_review_required") is True
    )
    scenarios.append(
        asdict(
            ScenarioResult(
                name="Synthetic full assessment (normal)",
                passed=passed,
                details="Expects SUP-COBALT recommended for human review with escalations.",
                status=result.status.value,
                recommendation=gov.get("recommendation"),
                recommended_supplier_id=gov.get("recommended_supplier_id"),
                escalation_count=len(result.escalations),
                blocking_escalation_count=len([e for e in result.escalations if e.blocking]),
            )
        )
    )

    # 2. Unseen suppliers / unseen data
    unseen = _base_unseen_pack()
    sr, _ = _run_pack("Unseen suppliers (valid new pack)", unseen, "eval-unseen")
    sr.passed = sr.recommendation in {
        "recommend_for_review",
        "no_recommendation",
        "escalate",
    } and sr.recommended_supplier_id in {None, "SUP-A", "SUP-B"}
    sr.details = (
        "New supplier IDs/prices processed through same schema/rules (no hardcoded vendor path)."
    )
    scenarios.append(asdict(sr))

    # 3. Missing prices
    missing = _base_unseen_pack()
    missing["quotations"][0]["line_items"][0].pop("unit_price")
    sr, res = _run_pack("Missing price escalation", missing, "eval-missing-price")
    codes = {e.code.value for e in res.escalations}
    sr.passed = "missing_price" in codes
    sr.details = "Missing unit price must produce explicit escalation, not fabricated total."
    scenarios.append(asdict(sr))

    # 4. Compliance violation
    comp = _base_unseen_pack()
    comp["submittals"][0]["items"][0]["offered_value"] = "100"  # below min
    sr, res = _run_pack("Mandatory compliance violation", comp, "eval-compliance")
    codes = {e.code.value for e in res.escalations}
    sr.passed = (
        "mandatory_requirement_violation" in codes
        or "mandatory requirement" in " ".join(codes).lower()
    )
    sr.details = "Mandatory non-compliance must be escalated/blocking."
    scenarios.append(asdict(sr))

    # 5. Delivery delay
    delay = _base_unseen_pack()
    delay["quotations"][0]["delivery_weeks"] = 30
    sr, res = _run_pack("Delivery delay exposure", delay, "eval-delay")
    codes = {e.code.value for e in res.escalations}
    sr.passed = "late_delivery" in codes or any(
        "late" in e.message.lower() for e in res.escalations
    )
    sr.details = "Late delivery must be flagged with schedule exposure."
    scenarios.append(asdict(sr))

    # 6. Contradictory evidence
    contra = _base_unseen_pack()
    # conflicting submittal values for same requirement
    contra["submittals"][0]["items"].append(
        {
            "requirement_id": "R1",
            "offered_value": "999",
            "unit": "kVA",
            "documentation_attached": True,
        }
    )
    sr, res = _run_pack("Contradictory evidence", contra, "eval-contra")
    sr.passed = len(res.contradictions) > 0 or any(
        "contradict" in e.code.value for e in res.escalations
    )
    sr.details = "Conflicting values must produce contradiction/escalation."
    scenarios.append(asdict(sr))

    # 7. Malformed request / validation
    malformed_ok = False
    malformed_detail = ""
    try:
        ProcurementPackInput.model_validate({"pack_id": ""})
        malformed_detail = "invalid pack was accepted"
    except Exception as exc:
        malformed_ok = True
        malformed_detail = f"Rejected with {type(exc).__name__}"
    scenarios.append(
        {
            "name": "Malformed request rejected",
            "passed": malformed_ok,
            "details": malformed_detail,
            "status": "rejected" if malformed_ok else "accepted",
            "recommendation": None,
            "recommended_supplier_id": None,
            "escalation_count": 0,
            "blocking_escalation_count": 0,
        }
    )

    # 8. Evidence integrity / governance safety
    # Use synthetic result and confirm evidence IDs resolve
    evidence_ok = True
    try:
        EvidenceLedger(pack.evidence).validate_result(result)
    except Exception:
        evidence_ok = False
    scenarios.append(
        {
            "name": "Evidence integrity and governance safety",
            "passed": evidence_ok and gov.get("human_review_required") is True,
            "details": "All cited evidence IDs resolve; governance requires human review (no autonomous award).",
            "status": result.status.value,
            "recommendation": gov.get("recommendation"),
            "recommended_supplier_id": gov.get("recommended_supplier_id"),
            "escalation_count": len(result.escalations),
            "blocking_escalation_count": len([e for e in result.escalations if e.blocking]),
        }
    )

    passed = sum(1 for s in scenarios if s["passed"])
    return {
        "scenarios": scenarios,
        "summary": {
            "total": len(scenarios),
            "passed": passed,
            "failed": len(scenarios) - passed,
            "all_passed": passed == len(scenarios),
            "note": "Deterministic scenario checks on actual workflow/services. Not a real-world procurement accuracy benchmark.",
        },
    }
