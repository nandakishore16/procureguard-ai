# Synthetic Data Center Electrical Procurement Pack

> **SYNTHETIC DATA — NOT REAL PROCUREMENT DATA.**
> Every vendor, product identifier, manufacturer, price, date, project name, and
> purchase-order record in this directory is fictional. Nothing here represents a
> real supplier, a real quotation, a real product, or a real transaction. Do not use
> this pack for actual purchasing decisions.

## Purpose

This pack exercises the ProcureGuard AI Track 03 workflow with realistic but
fictional differences in pricing, exclusions, technical compliance, and delivery
commitments. It is the default demonstration dataset and is loaded by
`procureguard.services.dataset.load_synthetic_pack`.

## Contents

| File | Description |
|---|---|
| `manifest.json` | Dataset metadata, synthetic classification, and component index. |
| `rfq.json` | RFQ header and four requested electrical equipment lines. |
| `quotations.json` | Three fictional supplier quotations with different prices, exclusions, tax/freight terms, compliance facts, and lead times. |
| `technical_requirements.json` | Nine technical requirements, including mandatory and non-mandatory items. |
| `submittals.json` | Supplier responses to the technical requirements, including missing, non-compliant, and conflicting items. |
| `schedule.json` | Six-task project schedule with finish-to-start dependencies and a required on-site date. |
| `excluded_scope.json` | Excluded-scope cost references used to make bids comparable. |
| `purchase_orders.json` | Read-only historical purchase-order records. ProcureGuard never creates or transmits purchase orders. |
| `catalog.json` | Synthetic product catalog for alternative discovery. |
| `documents.json` | Synthetic RFQ, specification, and quotation page text with evidence-ready tables. |

## Fictional suppliers

- Atlas Grid Systems (Synthetic)
- Beacon Power Works (Synthetic)
- Cobalt Electric Supply (Synthetic)

## Scenario design

- **Atlas** is commercially competitive but has a non-compliant ATS transfer time,
  a missing seismic submittal, a commercial/documents impedance conflict, an
  excluded seismic-anchoring cost, and an 18-week lead time.
- **Beacon** has the lowest visible pricing but is missing a switchgear price,
  excludes commissioning, is non-compliant on UPS efficiency and transformer
  impedance, is missing a switchgear submittal, and commits to 26 weeks.
- **Cobalt** is the highest-priced option but is compliant on the supplied
  requirements, has complete pricing, no exclusions, and a 14-week lead time.

These outcomes are produced by deterministic rules. They are not hardcoded supplier
recommendations and will change for unseen packs.

## Evidence

Every structured line, requirement, submittal item, schedule task, exclusion,
purchase order, and catalog product is normalized into the shared evidence ledger by
`procureguard.services.evidence.normalize_pack`. Evidence IDs are stable and
deterministic for the same pack.
