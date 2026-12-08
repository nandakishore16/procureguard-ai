"""Advisory corrective steps derived from validated procurement findings."""

from __future__ import annotations

from procureguard.schemas.agents import MitigationAction
from procureguard.schemas.findings import Escalation, EscalationCode, Finding
from procureguard.schemas.procurement import ProcurementPack
from procureguard.services.governance import subject_owner

_ACTIONS = {
    EscalationCode.MISSING_PRICE: "Obtain a revised quotation that prices the missing line or exclusion.",
    EscalationCode.MANDATORY_REQUIREMENT_VIOLATION: (
        "Obtain a revised submittal with evidence that the offered product meets the clause."
    ),
    EscalationCode.LATE_DELIVERY: (
        "Request an evidenced delivery commitment and have the scheduler reassess affected tasks."
    ),
    EscalationCode.CONTRADICTORY_DOCUMENTS: (
        "Identify the controlling document revision and reconcile the conflicting statements."
    ),
    EscalationCode.CONTRADICTORY_TERMS: (
        "Reconcile the competing terms and record which source controls before recalculating."
    ),
    EscalationCode.UNSUPPORTED_LEAD_TIME: "Obtain a dated lead-time commitment tied to the quotation.",
    EscalationCode.MISSING_DATE: "Obtain a dated commitment or confirmed project milestone.",
    EscalationCode.UNVERIFIABLE_REQUIREMENT: (
        "Obtain the requirement response and supporting technical documentation."
    ),
    EscalationCode.AMBIGUOUS_SCOPE: "Confirm inclusions, exclusions, and any additional charges.",
    EscalationCode.INVALID_EVIDENCE: "Replace the unsupported value with a verifiable source reference.",
    EscalationCode.INSUFFICIENT_EVIDENCE: "Provide the missing source records and rerun the assessment.",
    EscalationCode.MISSING_FIELD: "Provide a revised source document with the missing field.",
    EscalationCode.MISSING_DOCUMENT: "Supply the missing procurement document and verify its revision.",
    EscalationCode.MISSING_SUBMITTAL: "Supply the dated submittal linked to the quotation.",
    EscalationCode.MISSING_REQUIREMENT: "Supply the controlling specification clause.",
}


def build_mitigations(
    pack: ProcurementPack, findings: list[Finding], escalations: list[Escalation]
) -> list[MitigationAction]:
    """Link supported escalation types to reviewer actions and their source IDs."""
    owners = {quotation.quotation_id: quotation.supplier_id for quotation in pack.quotations}
    owners.update({submittal.submittal_id: submittal.supplier_id for submittal in pack.submittals})
    supplier_ids = set(owners.values())
    mitigations = []
    for escalation in escalations:
        action = _ACTIONS.get(escalation.code)
        if action is None:
            continue
        relevant_findings = [
            finding
            for finding in findings
            if (
                bool(escalation.subject_id and escalation.subject_id == finding.subject_id)
                or bool(set(escalation.evidence_ids).intersection(finding.evidence_ids))
            )
        ]
        supplier_id = subject_owner(escalation.subject_id, supplier_ids, owners)
        if (
            not relevant_findings
            and supplier_id
            and escalation.code == EscalationCode.MANDATORY_REQUIREMENT_VIOLATION
        ):
            relevant_findings = [
                finding
                for finding in findings
                if finding.category == "submittal_compliance" and finding.subject_id == supplier_id
            ]
        linked_finding = relevant_findings[0] if relevant_findings else None
        mitigations.append(
            MitigationAction(
                escalation_id=escalation.escalation_id,
                supplier_id=supplier_id,
                finding_id=linked_finding.finding_id if linked_finding else None,
                evidence_ids=escalation.evidence_ids,
                priority=escalation.severity,
                action=action,
                required_information=escalation.missing_evidence,
            )
        )
    return mitigations
