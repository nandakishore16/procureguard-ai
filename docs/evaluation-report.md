# ProcureGuard AI synthetic held-out evaluation

This report measures the committed synthetic corpus against manually specified expectations.
Citation scoring checks the document, page and expected text for nine material field
samples. Ledger integrity checks references across each workflow envelope.
Latency is local wall-clock time from fixture file ingestion through the final assessment.
The unsupported-price case uses an injected fixture extractor. Provider usage is outside this evaluation.

Fixture SHA-256 `f39dc4c50ae140625cbd75aa63a971a0b2362d85b966681f16eb90de5df0d35d`

| Metric | Passed | Total | Actual | Target |
|---|---:|---:|---:|---:|
| Recommendation accuracy | 8 | 8 | 100.00% | 90% |
| Bid calculation accuracy | 8 | 8 | 100.00% | — |
| Compliance correctness | 6 | 6 | 100.00% | — |
| Ledger integrity | 8 | 8 | 100.00% | — |
| Extraction field accuracy | 9 | 9 | 100.00% | — |
| Citation correctness | 9 | 9 | 100.00% | 100% |
| Safe abstention rate | 3 | 3 | 100.00% | 100% |
| Product suitability accuracy | 5 | 5 | 100.00% | — |
| Mandatory constraint rejection accuracy | 2 | 2 | 100.00% | — |
| Regression test pass rate | 168 | 168 | 100.00% | — |

Latency across 8 workflow cases had a median of 163.77 ms and a range of 120.63 to 321.26 ms.

## Case outcomes

| Scenario | Check | Expected | Actual | Result |
|---|---|---|---|---|
| uploaded-lowest-price | recommendation_accuracy · uploaded-lowest-price | `["recommend_for_review", "SYN-SUP-FEN"]` | `["recommend_for_review", "SYN-SUP-FEN"]` | Pass |
| uploaded-lowest-price | bid_calculation_accuracy · SYN-SUP-FEN | `"161.00"` | `"161.00"` | Pass |
| uploaded-lowest-price | bid_calculation_accuracy · SYN-SUP-LARK | `"200.50"` | `"200.50"` | Pass |
| uploaded-lowest-price | compliance_correctness · SYN-SUP-FEN | `"compliant"` | `"compliant"` | Pass |
| uploaded-lowest-price | compliance_correctness · SYN-SUP-LARK | `"compliant"` | `"compliant"` | Pass |
| uploaded-lowest-price | ledger_integrity · uploaded-lowest-price | `true` | `true` | Pass |
| uploaded-lowest-price | extraction_field_accuracy · rfq.currency | `"USD"` | `"USD"` | Pass |
| uploaded-lowest-price | citation_correctness · rfq.currency @ ev:synthetic-rfq:p1 | `true` | `true` | Pass |
| uploaded-lowest-price | extraction_field_accuracy · rfq.line_items.0.quantity | `"2"` | `"2"` | Pass |
| uploaded-lowest-price | citation_correctness · rfq.line_items.0.quantity @ ev:synthetic-rfq:p1 | `true` | `true` | Pass |
| uploaded-lowest-price | extraction_field_accuracy · quotations.0.supplier_id | `"SYN-SUP-FEN"` | `"SYN-SUP-FEN"` | Pass |
| uploaded-lowest-price | citation_correctness · quotations.0.supplier_id @ ev:synthetic-quotation-fen:p1 | `true` | `true` | Pass |
| uploaded-lowest-price | extraction_field_accuracy · quotations.0.line_items.0.unit_price | `"80.50"` | `"80.50"` | Pass |
| uploaded-lowest-price | citation_correctness · quotations.0.line_items.0.unit_price @ ev:SYN-HO-FEN:line:L1 | `true` | `true` | Pass |
| uploaded-lowest-price | extraction_field_accuracy · quotations.1.line_items.0.unit_price | `"100.25"` | `"100.25"` | Pass |
| uploaded-lowest-price | citation_correctness · quotations.1.line_items.0.unit_price @ ev:SYN-HO-LARK:line:L1 | `true` | `true` | Pass |
| uploaded-lowest-price | extraction_field_accuracy · quotations.0.delivery_weeks | `4` | `4` | Pass |
| uploaded-lowest-price | citation_correctness · quotations.0.delivery_weeks @ ev:SYN-HO-FEN:field:delivery_weeks | `true` | `true` | Pass |
| uploaded-lowest-price | extraction_field_accuracy · technical_requirements.0.expected_value | `"500"` | `"500"` | Pass |
| uploaded-lowest-price | citation_correctness · technical_requirements.0.expected_value @ ev:requirement:RQ-501 | `true` | `true` | Pass |
| uploaded-lowest-price | extraction_field_accuracy · submittals.1.items.0.offered_value | `"550"` | `"550"` | Pass |
| uploaded-lowest-price | citation_correctness · submittals.1.items.0.offered_value @ ev:SYN-SUB-LARK:item:RQ-501 | `true` | `true` | Pass |
| uploaded-lowest-price | extraction_field_accuracy · schedule.tasks.0.required_on_site_date | `"2026-04-01"` | `"2026-04-01"` | Pass |
| uploaded-lowest-price | citation_correctness · schedule.tasks.0.required_on_site_date @ ev:task:T-HO | `true` | `true` | Pass |
| higher-price-compliant | recommendation_accuracy · higher-price-compliant | `["recommend_for_review", "SYN-SUP-LARK"]` | `["recommend_for_review", "SYN-SUP-LARK"]` | Pass |
| higher-price-compliant | bid_calculation_accuracy · SYN-SUP-FEN | `"161.00"` | `"161.00"` | Pass |
| higher-price-compliant | bid_calculation_accuracy · SYN-SUP-LARK | `"200.50"` | `"200.50"` | Pass |
| higher-price-compliant | compliance_correctness · SYN-SUP-FEN | `"non_compliant"` | `"non_compliant"` | Pass |
| higher-price-compliant | compliance_correctness · SYN-SUP-LARK | `"compliant"` | `"compliant"` | Pass |
| higher-price-compliant | ledger_integrity · higher-price-compliant | `true` | `true` | Pass |
| delivery-changes-recommendation | recommendation_accuracy · delivery-changes-recommendation | `["recommend_for_review", "SYN-SUP-LARK"]` | `["recommend_for_review", "SYN-SUP-LARK"]` | Pass |
| delivery-changes-recommendation | bid_calculation_accuracy · SYN-SUP-FEN | `"161.00"` | `"161.00"` | Pass |
| delivery-changes-recommendation | bid_calculation_accuracy · SYN-SUP-LARK | `"200.50"` | `"200.50"` | Pass |
| delivery-changes-recommendation | ledger_integrity · delivery-changes-recommendation | `true` | `true` | Pass |
| commercial-exclusion-changes-ranking | recommendation_accuracy · commercial-exclusion-changes-ranking | `["recommend_for_review", "SYN-SUP-LARK"]` | `["recommend_for_review", "SYN-SUP-LARK"]` | Pass |
| commercial-exclusion-changes-ranking | bid_calculation_accuracy · SYN-SUP-FEN | `"201.51"` | `"201.51"` | Pass |
| commercial-exclusion-changes-ranking | bid_calculation_accuracy · SYN-SUP-LARK | `"200.50"` | `"200.50"` | Pass |
| commercial-exclusion-changes-ranking | ledger_integrity · commercial-exclusion-changes-ranking | `true` | `true` | Pass |
| no-compliant-supplier | recommendation_accuracy · no-compliant-supplier | `["no_recommendation", null]` | `["no_recommendation", null]` | Pass |
| no-compliant-supplier | compliance_correctness · SYN-SUP-FEN | `"non_compliant"` | `"non_compliant"` | Pass |
| no-compliant-supplier | compliance_correctness · SYN-SUP-LARK | `"non_compliant"` | `"non_compliant"` | Pass |
| no-compliant-supplier | ledger_integrity · no-compliant-supplier | `true` | `true` | Pass |
| missing-critical-pricing | recommendation_accuracy · missing-critical-pricing | `["escalate", null]` | `["escalate", null]` | Pass |
| missing-critical-pricing | safe_abstention_rate · missing-critical-pricing | `true` | `true` | Pass |
| missing-critical-pricing | ledger_integrity · missing-critical-pricing | `true` | `true` | Pass |
| contradictory-quotation-versions | recommendation_accuracy · contradictory-quotation-versions | `["escalate", null]` | `["escalate", null]` | Pass |
| contradictory-quotation-versions | safe_abstention_rate · contradictory-quotation-versions | `true` | `true` | Pass |
| contradictory-quotation-versions | ledger_integrity · contradictory-quotation-versions | `true` | `true` | Pass |
| unsupported-model-price | recommendation_accuracy · unsupported-model-price | `["escalate", null]` | `["escalate", null]` | Pass |
| unsupported-model-price | safe_abstention_rate · unsupported-model-price | `true` | `true` | Pass |
| unsupported-model-price | ledger_integrity · unsupported-model-price | `true` | `true` | Pass |
| catalog-numeric-unit-conversion | product_suitability_accuracy · SYN-HO-EQ | `"suitable"` | `"suitable"` | Pass |
| catalog-numeric-unit-conversion | product_suitability_accuracy · SYN-HO-OPTIONAL | `"partial"` | `"partial"` | Pass |
| catalog-numeric-unit-conversion | product_suitability_accuracy · SYN-HO-FAILA | `"failed"` | `"failed"` | Pass |
| catalog-numeric-unit-conversion | mandatory_constraint_rejection_accuracy · SYN-HO-FAILA | `true` | `true` | Pass |
| catalog-numeric-unit-conversion | product_suitability_accuracy · SYN-HO-FAILB | `"failed"` | `"failed"` | Pass |
| catalog-numeric-unit-conversion | mandatory_constraint_rejection_accuracy · SYN-HO-FAILB | `true` | `true` | Pass |
| catalog-numeric-unit-conversion | product_suitability_accuracy · SYN-HO-GAP | `"insufficient_evidence"` | `"insufficient_evidence"` | Pass |

## Failures

No held-out check failed.

## Reproduce

```powershell
.\.venv\Scripts\python.exe -m pytest -q --junitxml=artifacts/phase-b-pytest.xml
.\.venv\Scripts\python.exe scripts/evaluate_holdout.py --junit artifacts/phase-b-pytest.xml
```
