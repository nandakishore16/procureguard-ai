"""End-to-end deterministic workflow tests, including unseen supplier data."""

from __future__ import annotations

from procureguard.agents import workflow as workflow_agent
from procureguard.schemas.common import AgentName, AgentStatus
from procureguard.schemas.procurement import SubmittalItem, SupplierSubmittal
from procureguard.services.evidence import EvidenceLedger
from procureguard.services.workflow import run_workflow
from tests.helpers import line, make_pack, make_request, quotation, submittal


def _compliant_submittal(supplier_id: str) -> SupplierSubmittal:
    return submittal(
        supplier_id,
        items=[
            SubmittalItem(
                requirement_id="R-RATING",
                offered_value="500",
                unit="kVA",
                documentation_attached=True,
            ),
            SubmittalItem(
                requirement_id="R-EFF",
                offered_value="96.5",
                unit="percent",
                documentation_attached=True,
            ),
            SubmittalItem(
                requirement_id="R-TRANSFER",
                offered_value="95",
                unit="ms",
                documentation_attached=True,
            ),
            SubmittalItem(
                requirement_id="R-IMP",
                offered_value="5.80",
                unit="percent",
                documentation_attached=True,
            ),
        ],
    )


def test_synthetic_workflow_end_to_end() -> None:
    from procureguard.services.dataset import load_synthetic_pack

    pack = load_synthetic_pack()
    result = run_workflow(pack, run_id="run-synthetic")
    assert result.agent_name == AgentName.WORKFLOW
    assert result.pack_id == pack.pack_id
    assert result.synthetic is True
    assert result.status == AgentStatus.ESCALATED
    assert result.payload["governance"]["recommended_supplier_id"] == "SUP-COBALT"
    assert result.payload["bid_leveling"]["ranking"] == ["SUP-ATLAS", "SUP-COBALT"]
    assert result.payload["compliance"]["requirement_count"] == 9
    assert result.payload["schedule_risk"]["required_date"] == "2027-03-15"
    assert result.payload["document_intelligence"]["fact_count"] > 0
    EvidenceLedger(pack.evidence).validate_result(result)


def test_workflow_core_is_deterministic_for_same_input() -> None:
    from procureguard.services.dataset import load_synthetic_pack

    pack = load_synthetic_pack()
    first = run_workflow(pack, run_id="run-a")
    second = run_workflow(pack, run_id="run-b")
    assert first.payload == second.payload
    assert [finding.finding_id for finding in first.findings] == [
        finding.finding_id for finding in second.findings
    ]
    assert [escalation.escalation_id for escalation in first.escalations] == [
        escalation.escalation_id for escalation in second.escalations
    ]


def test_workflow_recommendation_follows_unseen_data_not_supplier_names() -> None:
    pack = make_pack(
        pack_id="pack-unseen",
        quotations=[
            quotation("SUP-X", lines=[line(unit_price="70.00")]),
            quotation("SUP-Y", lines=[line(unit_price="60.00")]),
        ],
        submittals=[
            _compliant_submittal("SUP-X"),
            submittal(
                "SUP-Y",
                items=[
                    SubmittalItem(
                        requirement_id="R-RATING",
                        offered_value="500",
                        unit="kVA",
                        documentation_attached=True,
                    ),
                    SubmittalItem(
                        requirement_id="R-EFF",
                        offered_value="90",
                        unit="percent",
                        documentation_attached=True,
                    ),
                    SubmittalItem(
                        requirement_id="R-TRANSFER",
                        offered_value="95",
                        unit="ms",
                        documentation_attached=True,
                    ),
                    SubmittalItem(
                        requirement_id="R-IMP",
                        offered_value="5.80",
                        unit="percent",
                        documentation_attached=True,
                    ),
                ],
            ),
        ],
    )
    result = run_workflow(pack, run_id="run-unseen")
    assert result.payload["bid_leveling"]["ranking"][0] == "SUP-Y"
    assert result.payload["governance"]["recommended_supplier_id"] == "SUP-X"


def test_workflow_agent_entry_point_is_callable() -> None:
    pack = make_pack()
    request = make_request(pack, AgentName.WORKFLOW)
    result = workflow_agent.run(request)
    assert result.agent_name == AgentName.WORKFLOW
    assert result.run_id == request.run_id
    assert result.telemetry.model_calls == 0
    assert result.telemetry.input_tokens is None


def test_mitigations_link_to_actual_escalations_and_evidence() -> None:
    from procureguard.services.dataset import load_synthetic_pack

    pack = load_synthetic_pack()
    result = run_workflow(pack, run_id="mitigation-demo")

    mitigations = {item["escalation_id"]: item for item in result.payload["mitigations"]}
    violations = [
        item for item in result.escalations if item.code.value == "mandatory_requirement_violation"
    ]
    assert violations
    finding_ids = {finding.finding_id for finding in result.findings}
    ledger = EvidenceLedger(pack.evidence)
    for violation in violations:
        mitigation = mitigations[violation.escalation_id]
        assert mitigation["supplier_id"] == violation.subject_id.split(":")[0]
        assert mitigation["priority"] == "critical"
        assert mitigation["finding_id"] in finding_ids
        assert mitigation["evidence_ids"] == violation.evidence_ids
        assert "revised submittal" in mitigation["action"]
        for evidence_id in mitigation["evidence_ids"]:
            ledger.require(evidence_id)
