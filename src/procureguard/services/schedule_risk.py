"""Schedule and delivery-risk service with dependency propagation."""

from __future__ import annotations

from datetime import date, timedelta

from procureguard.schemas.agents import DeliveryAssessment, RiskItem, ScheduleRiskPayload
from procureguard.schemas.common import AgentStatus, FindingStatus, Severity
from procureguard.schemas.findings import EscalationCode
from procureguard.schemas.procurement import ProcurementPack, SchedulePlan
from procureguard.services.confidence import build_confidence, make_escalation, make_finding
from procureguard.services.evidence import quote_delivery_evidence_id, task_evidence_id
from procureguard.services.outcome import AgentOutcome


def _dependency_graph(schedule: SchedulePlan) -> tuple[dict[str, list[str]], list[str]]:
    graph: dict[str, list[str]] = {task.task_id: [] for task in schedule.tasks}
    issues: list[str] = []
    for dependency in schedule.dependencies:
        if dependency.predecessor_id not in graph:
            issues.append(f"predecessor {dependency.predecessor_id} does not exist")
            continue
        if dependency.successor_id not in graph:
            issues.append(f"successor {dependency.successor_id} does not exist")
            continue
        graph[dependency.predecessor_id].append(dependency.successor_id)
    return graph, issues


def _has_cycle(graph: dict[str, list[str]]) -> bool:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        for successor in graph.get(node, []):
            if visit(successor):
                return True
        visiting.remove(node)
        visited.add(node)
        return False

    return any(visit(node) for node in graph)


def _downstream(graph: dict[str, list[str]], starts: list[str]) -> list[str]:
    seen: set[str] = set()
    stack = list(starts)
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        stack.extend(graph.get(node, []))
    return sorted(seen)


def _required_task(pack: ProcurementPack) -> tuple[str | None, date | None]:
    candidates: list[tuple[date, str]] = []
    if pack.schedule is not None:
        for task in pack.schedule.tasks:
            if task.requires_equipment and task.required_on_site_date is not None:
                candidates.append((task.required_on_site_date, task.task_id))
    if candidates:
        candidates.sort()
        return candidates[0][1], candidates[0][0]
    if pack.rfq is not None:
        return None, pack.rfq.required_on_site_date
    return None, None


def evaluate_schedule_risk(pack: ProcurementPack) -> AgentOutcome:
    """Compare supplier delivery commitments with required dates and dependencies."""
    findings = []
    escalations = []
    risks: list[RiskItem] = []
    deliveries: list[DeliveryAssessment] = []
    mitigations = [
        "Request a written recovery schedule with expedite milestones.",
        "Evaluate a compliant alternative supplier with a shorter committed lead time.",
        "Re-sequence dependent installation tasks only with project controls approval.",
    ]

    if pack.schedule is None:
        escalations.append(
            make_escalation(
                code=EscalationCode.MISSING_DATE,
                subject=pack.pack_id,
                message="No project schedule was supplied; delivery dates cannot be validated.",
                severity=Severity.CRITICAL,
                missing_evidence=["project schedule and required on-site date"],
                evidence_ids=[],
            )
        )
        payload = ScheduleRiskPayload()
        return AgentOutcome(
            status=AgentStatus.ESCALATED,
            summary="No project schedule supplied; delivery risk cannot be assessed.",
            payload=payload.model_dump(mode="json"),
            escalations=escalations,
            confidence=build_confidence(
                source_completeness=0.0,
                extraction_quality=1.0,
                rule_coverage=0.0,
                cross_source_consistency=1.0,
            ),
        )

    graph, graph_issues = _dependency_graph(pack.schedule)
    for issue in graph_issues:
        escalations.append(
            make_escalation(
                code=EscalationCode.IMPOSSIBLE_SEQUENCE,
                subject=pack.schedule.schedule_id,
                message=f"Schedule dependency is invalid: {issue}.",
                severity=Severity.CRITICAL,
                missing_evidence=[issue],
                evidence_ids=[],
            )
        )
    if _has_cycle(graph):
        escalations.append(
            make_escalation(
                code=EscalationCode.IMPOSSIBLE_SEQUENCE,
                subject=pack.schedule.schedule_id,
                message="Schedule dependency graph contains a cycle and cannot be sequenced.",
                severity=Severity.CRITICAL,
                missing_evidence=["acyclic task dependency graph"],
                evidence_ids=[],
            )
        )

    required_task_id, required_date = _required_task(pack)
    if required_date is None:
        escalations.append(
            make_escalation(
                code=EscalationCode.MISSING_DATE,
                subject=pack.pack_id,
                message=(
                    "No required on-site date exists on an equipment task or the RFQ; "
                    "delivery variance cannot be calculated."
                ),
                severity=Severity.CRITICAL,
                missing_evidence=["required on-site date"],
                evidence_ids=[],
            )
        )

    affected_tasks = _downstream(graph, [required_task_id]) if required_task_id is not None else []
    if required_task_id is not None and required_task_id not in affected_tasks:
        affected_tasks.insert(0, required_task_id)

    project_finish_target = pack.schedule.project_finish_target
    if project_finish_target is None:
        task_dates = [
            task.required_on_site_date
            for task in pack.schedule.tasks
            if task.required_on_site_date is not None
        ]
        project_finish_target = max(task_dates) if task_dates else None

    total_assessed = 0
    late_count = 0
    impacted_finish: date | None = None

    for quotation in pack.quotations:
        delivery_evidence = quote_delivery_evidence_id(quotation.quotation_id)
        issued_date = quotation.issued_date or (pack.rfq.issued_date if pack.rfq else None)
        promised_date: date | None = None
        variance: int | None = None
        late = False
        evidence_ids = [delivery_evidence]
        if required_task_id is not None:
            evidence_ids.append(task_evidence_id(required_task_id))

        if quotation.delivery_weeks is None:
            escalations.append(
                make_escalation(
                    code=EscalationCode.UNSUPPORTED_LEAD_TIME,
                    subject=quotation.quotation_id,
                    message=(
                        f"Quotation {quotation.quotation_id} does not state a delivery lead "
                        "time; schedule risk is unverifiable."
                    ),
                    severity=Severity.HIGH,
                    missing_evidence=[f"delivery lead time for {quotation.quotation_id}"],
                    evidence_ids=[delivery_evidence],
                )
            )
        elif issued_date is None:
            escalations.append(
                make_escalation(
                    code=EscalationCode.MISSING_DATE,
                    subject=quotation.quotation_id,
                    message=(
                        f"Quotation {quotation.quotation_id} has a lead time but no issue date "
                        "and the RFQ provides no issue date; the promised date is unknown."
                    ),
                    severity=Severity.HIGH,
                    missing_evidence=[f"issue date for {quotation.quotation_id}"],
                    evidence_ids=[delivery_evidence],
                )
            )
        elif required_date is not None:
            promised_date = issued_date + timedelta(days=quotation.delivery_weeks * 7)
            variance = (promised_date - required_date).days
            late = variance > 0
            total_assessed += 1
            if late:
                late_count += 1
                if impacted_finish is None or promised_date > impacted_finish:
                    impacted_finish = promised_date
                affected_ids = affected_tasks or []
                for task_id in affected_ids:
                    if task_evidence_id(task_id) not in evidence_ids:
                        evidence_ids.append(task_evidence_id(task_id))
                escalations.append(
                    make_escalation(
                        code=EscalationCode.LATE_DELIVERY,
                        subject=quotation.quotation_id,
                        message=(
                            f"{quotation.supplier_name} commits to {promised_date}, which is "
                            f"{variance} days after the required date {required_date}."
                        ),
                        severity=Severity.HIGH,
                        missing_evidence=["delivery on or before the required date"],
                        blocking=False,
                        evidence_ids=list(dict.fromkeys(evidence_ids)),
                    )
                )
                risks.append(
                    RiskItem(
                        risk_id=f"risk:late:{quotation.quotation_id}",
                        description=(
                            f"{quotation.supplier_name} delivery is {variance} days late; "
                            f"{len(affected_tasks)} downstream task(s) are exposed."
                        ),
                        severity=Severity.HIGH,
                        mitigation=(
                            "Require a written expedite plan or select an on-time compliant "
                            "supplier."
                        ),
                        evidence_ids=list(dict.fromkeys(evidence_ids)),
                    )
                )
            findings.append(
                make_finding(
                    agent="schedule_risk",
                    key=f"{quotation.quotation_id}:delivery",
                    category="delivery_schedule",
                    status=FindingStatus.FAIL if late else FindingStatus.PASS,
                    statement=(
                        f"{quotation.supplier_name}: promised {promised_date}, required "
                        f"{required_date}, variance {variance} days."
                    ),
                    evidence_ids=list(dict.fromkeys(evidence_ids)),
                    confidence=build_confidence(
                        source_completeness=1.0,
                        extraction_quality=1.0,
                        rule_coverage=1.0,
                        cross_source_consistency=1.0,
                    ),
                    limitations=(
                        ["Late delivery creates downstream schedule exposure."] if late else []
                    ),
                    subject_id=quotation.supplier_id,
                )
            )

        deliveries.append(
            DeliveryAssessment(
                quotation_id=quotation.quotation_id,
                supplier_id=quotation.supplier_id,
                supplier_name=quotation.supplier_name,
                committed_weeks=quotation.delivery_weeks,
                issued_date=issued_date,
                promised_date=promised_date,
                required_date=required_date,
                variance_days=variance,
                late=late,
                downstream_impact_days=max(variance or 0, 0),
                affected_tasks=affected_tasks if late else [],
                evidence_ids=list(dict.fromkeys(evidence_ids)),
            )
        )

    if impacted_finish is not None and project_finish_target is not None:
        impacted_finish = project_finish_target + timedelta(
            days=max((impacted_finish - required_date).days if required_date else 0, 0)
        )

    payload = ScheduleRiskPayload(
        required_date=required_date,
        project_finish_target=project_finish_target,
        impacted_finish_date=impacted_finish,
        deliveries=deliveries,
        risks=risks,
        mitigations=mitigations if risks else [],
    )
    status = (
        AgentStatus.ESCALATED
        if any(escalation.blocking for escalation in escalations)
        else AgentStatus.OK
    )
    confidence = build_confidence(
        source_completeness=total_assessed / max(len(pack.quotations), 1),
        extraction_quality=1.0,
        rule_coverage=(total_assessed / max(len(pack.quotations), 1)),
        cross_source_consistency=max(0.0, 1.0 - 0.1 * late_count),
    )
    return AgentOutcome(
        status=status,
        summary=(
            f"Assessed delivery commitments from {len(pack.quotations)} suppliers against "
            f"{required_date}; {late_count} late."
        ),
        payload=payload.model_dump(mode="json"),
        findings=findings,
        escalations=escalations,
        confidence=confidence,
    )
