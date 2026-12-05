"""Schedule and delivery-risk tests with dependency propagation."""

from __future__ import annotations

from datetime import date

from procureguard.agents.schedule_risk import run as run_schedule_risk
from procureguard.schemas.common import AgentName, AgentStatus
from procureguard.schemas.findings import EscalationCode
from procureguard.schemas.procurement import (
    ProcurementPackInput,
    ScheduleDependency,
    SchedulePlan,
    ScheduleTask,
)
from procureguard.services.evidence import EvidenceLedger, normalize_pack
from procureguard.services.schedule_risk import evaluate_schedule_risk
from tests.helpers import make_pack, make_request, quotation, schedule


def test_on_time_delivery_passes() -> None:
    pack = make_pack(quotations=[quotation("SUP-A", delivery_weeks=10)])
    outcome = evaluate_schedule_risk(pack)
    delivery = outcome.payload["deliveries"][0]
    # 2026-12-01 + 70 days = 2027-02-09, before 2027-03-15.
    assert delivery["promised_date"] == "2027-02-09"
    assert delivery["late"] is False
    assert delivery["variance_days"] < 0
    assert not outcome.payload["risks"]
    assert outcome.status == AgentStatus.OK


def test_late_delivery_creates_risk_and_downstream_exposure() -> None:
    pack = make_pack(quotations=[quotation("SUP-A", delivery_weeks=18)])
    outcome = evaluate_schedule_risk(pack)
    delivery = outcome.payload["deliveries"][0]
    assert delivery["promised_date"] == "2027-04-06"
    assert delivery["late"] is True
    assert delivery["variance_days"] == 22
    assert "T-PROC" in delivery["affected_tasks"]
    assert "T-INSTALL" in delivery["affected_tasks"]
    assert outcome.payload["risks"]
    assert any(
        escalation.code == EscalationCode.LATE_DELIVERY for escalation in outcome.escalations
    )


def test_missing_lead_time_is_unverifiable() -> None:
    pack = make_pack(quotations=[quotation("SUP-A", delivery_weeks=None)])
    outcome = evaluate_schedule_risk(pack)
    delivery = outcome.payload["deliveries"][0]
    assert delivery["promised_date"] is None
    assert delivery["late"] is False
    assert any(
        escalation.code == EscalationCode.UNSUPPORTED_LEAD_TIME
        for escalation in outcome.escalations
    )
    assert outcome.status == AgentStatus.ESCALATED


def test_missing_schedule_escalates() -> None:
    pack = make_pack()
    pack = pack.model_copy(update={"schedule": None})
    outcome = evaluate_schedule_risk(pack)
    assert outcome.status == AgentStatus.ESCALATED
    assert any(escalation.code == EscalationCode.MISSING_DATE for escalation in outcome.escalations)


def test_dependency_cycle_is_impossible_sequence() -> None:
    cycle_schedule = schedule(
        tasks=[
            ScheduleTask(task_id="A", name="A", required_on_site_date=date(2027, 3, 15)),
            ScheduleTask(task_id="B", name="B", required_on_site_date=date(2027, 3, 20)),
        ],
        dependencies=[
            ScheduleDependency(dependency_id="D1", predecessor_id="A", successor_id="B"),
            ScheduleDependency(dependency_id="D2", predecessor_id="B", successor_id="A"),
        ],
    )
    pack = make_pack(schedule_plan=cycle_schedule)
    outcome = evaluate_schedule_risk(pack)
    assert any(
        escalation.code == EscalationCode.IMPOSSIBLE_SEQUENCE for escalation in outcome.escalations
    )
    assert outcome.status == AgentStatus.ESCALATED


def test_dependency_to_missing_task_is_impossible_sequence() -> None:
    broken = schedule(
        dependencies=[
            ScheduleDependency(
                dependency_id="D1",
                predecessor_id="T-PROC",
                successor_id="T-MISSING",
            )
        ]
    )
    pack = make_pack(schedule_plan=broken)
    outcome = evaluate_schedule_risk(pack)
    assert any(
        escalation.code == EscalationCode.IMPOSSIBLE_SEQUENCE for escalation in outcome.escalations
    )


def test_missing_required_date_escalates() -> None:
    pack_input = ProcurementPackInput(
        pack_id="pack-no-date",
        title="No required date",
        rfq=None,
        quotations=[quotation("SUP-A", delivery_weeks=10)],
        schedule=SchedulePlan(
            schedule_id="SCH-X",
            tasks=[ScheduleTask(task_id="T1", name="Procure", requires_equipment=True)],
            dependencies=[],
        ),
    )
    pack = normalize_pack(pack_input)
    outcome = evaluate_schedule_risk(pack)
    assert any(escalation.code == EscalationCode.MISSING_DATE for escalation in outcome.escalations)
    assert outcome.payload["required_date"] is None


def test_synthetic_pack_delivery_outcomes() -> None:
    from procureguard.services.dataset import load_synthetic_pack

    pack = load_synthetic_pack()
    outcome = evaluate_schedule_risk(pack)
    deliveries = {item["supplier_id"]: item for item in outcome.payload["deliveries"]}
    assert deliveries["SUP-ATLAS"]["promised_date"] == "2027-04-06"
    assert deliveries["SUP-ATLAS"]["late"] is True
    assert deliveries["SUP-BEACON"]["promised_date"] == "2027-06-01"
    assert deliveries["SUP-BEACON"]["late"] is True
    assert deliveries["SUP-COBALT"]["promised_date"] == "2027-03-09"
    assert deliveries["SUP-COBALT"]["late"] is False
    assert outcome.payload["required_date"] == "2027-03-15"


def test_schedule_agent_result_evidence_is_valid() -> None:
    pack = make_pack(quotations=[quotation("SUP-A", delivery_weeks=18)])
    result = run_schedule_risk(make_request(pack, AgentName.SCHEDULE_RISK))
    EvidenceLedger(pack.evidence).validate_result(result)
    assert result.telemetry.model_calls == 0
