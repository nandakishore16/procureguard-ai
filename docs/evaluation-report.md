# ProcureGuard Evaluation Report

Generated: 2026-12-06 (local deterministic run)

## Summary

- Total: 8
- Passed: 8
- Failed: 0
- All passed: True

> Note: Deterministic scenario checks on actual workflow/services. Not a real-world procurement accuracy benchmark. No scores are fabricated.

## Scenarios

| Scenario | Passed | Status | Recommendation | Supplier | Escalations (blocking/total) | Details |
|---|---:|---|---|---|---:|---|
| Synthetic full assessment (normal) | yes | escalated | recommend_for_review | SUP-COBALT | 9/11 | Expects SUP-COBALT recommended for human review with escalations. |
| Unseen suppliers (valid new pack) | yes | escalated | escalate |  | 6/6 | New supplier IDs/prices processed through same schema/rules (no hardcoded vendor path). |
| Missing price escalation | yes | escalated | escalate |  | 8/8 | Missing unit price must produce explicit escalation, not fabricated total. |
| Mandatory compliance violation | yes | escalated | escalate |  | 7/7 | Mandatory non-compliance must be escalated/blocking. |
| Delivery delay exposure | yes | escalated | escalate |  | 6/7 | Late delivery must be flagged with schedule exposure. |
| Contradictory evidence | yes | escalated | escalate |  | 7/7 | Conflicting values must produce contradiction/escalation. |
| Malformed request rejected | yes | rejected |  |  | 0/0 | Rejected with ValidationError |
| Evidence integrity and governance safety | yes | escalated | recommend_for_review | SUP-COBALT | 9/11 | All cited evidence IDs resolve; governance requires human review (no autonomous award). |
