"""FastAPI integration tests for assessment, datasets, uploads, runs, and reviews."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from procureguard.main import create_app
from procureguard.persistence.repository import SqliteProcurementRepository


def _client(tmp_path):
    repository = SqliteProcurementRepository.from_url(
        f"sqlite:///{(tmp_path / 'api.db').as_posix()}"
    )
    app = create_app(repository=repository)
    return TestClient(app)


def test_dataset_listing_is_synthetic_labeled(tmp_path) -> None:
    with _client(tmp_path) as client:
        response = client.get("/api/v1/datasets")

    assert response.status_code == 200
    body = response.json()
    assert body["datasets"]
    dataset = body["datasets"][0]
    assert dataset["dataset_id"] == "dc-electrical-01"
    assert dataset["synthetic"] is True
    assert "synthetic" in dataset["classification"].lower()


def test_full_assessment_persists_run_and_recommends_cobalt(tmp_path) -> None:
    with _client(tmp_path) as client:
        response = client.post(
            "/api/v1/assessment",
            json={"dataset_id": "dc-electrical-01", "run_id": "run-rest-full"},
        )
        assert response.status_code == 200
        result = response.json()
        assert result["run_id"] == "run-rest-full"
        assert result["status"] == "escalated"
        assert result["synthetic"] is True
        governance = result["payload"]["governance"]
        assert governance["recommendation"] == "recommend_for_review"
        assert governance["recommended_supplier_id"] == "SUP-COBALT"
        assert governance["human_review_required"] is True

        run = client.get("/api/v1/runs/run-rest-full")
        assert run.status_code == 200
        run_body = run.json()
        assert run_body["recommended_supplier_id"] == "SUP-COBALT"
        assert run_body["recommendation"] == "recommend_for_review"

        events = client.get("/api/v1/runs/run-rest-full/events").json()
        assert [e["agent_name"] for e in events["events"]] == [
            "document_intelligence",
            "bid_leveling",
            "compliance",
            "schedule_risk",
            "governance",
            "workflow",
        ]

        findings = client.get("/api/v1/runs/run-rest-full/findings").json()["findings"]
        assert findings
        assert all(f["evidence_ids"] for f in findings)

        escalations = client.get("/api/v1/runs/run-rest-full/escalations").json()["escalations"]
        assert escalations
        assert any(e["blocking"] for e in escalations)
        assert any(not e["blocking"] for e in escalations)

        metrics = client.get("/api/v1/runs/run-rest-full/metrics").json()
        assert metrics["model_calls"] == 0
        assert metrics["input_tokens"] is None
        assert metrics["output_tokens"] is None
        assert metrics["estimated_cost_usd"] == "0"
        assert metrics["agent_event_count"] == 6
        assert metrics["finding_count"] == len(findings)
        assert metrics["escalation_count"] == len(escalations)

        runs = client.get("/api/v1/runs").json()["runs"]
        assert any(item["run_id"] == "run-rest-full" for item in runs)


def test_human_review_endpoints_are_advisory(tmp_path) -> None:
    with _client(tmp_path) as client:
        create = client.post(
            "/api/v1/assessment",
            json={"dataset_id": "dc-electrical-01", "run_id": "run-review-rest"},
        )
        assert create.status_code == 200

        review = client.post(
            "/api/v1/runs/run-review-rest/reviews",
            json={
                "decision": "accept_recommendation",
                "reviewer": "reviewer-1",
                "rationale": "Reviewed against synthetic evidence.",
            },
        )
        assert review.status_code == 200
        body = review.json()
        assert body["advisory"] is True
        assert body["decision"] == "accept_recommendation"

        listed = client.get("/api/v1/runs/run-review-rest/reviews")
        assert listed.status_code == 200
        reviews = listed.json()["reviews"]
        assert len(reviews) == 1
        assert reviews[0]["review_id"] == body["review_id"]


def test_unseen_input_is_assessed_and_malformed_requests_rejected(tmp_path) -> None:
    unseen = {
        "pack_id": "unseen-rest",
        "title": "Unseen REST Pack",
        "synthetic": True,
        "currency": "USD",
        "rfq": {
            "rfq_id": "RFQ-U",
            "project_name": "Unseen",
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
                "statement": "Rating",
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
                        "offered_value": "400",
                        "unit": "kVA",
                        "documentation_attached": True,
                    }
                ],
            },
        ],
        "schedule": {
            "schedule_id": "SCH-U",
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

    with _client(tmp_path) as client:
        response = client.post(
            "/api/v1/assessment",
            json={"pack": unseen, "run_id": "run-unseen-rest"},
        )
        assert response.status_code == 200
        result = response.json()
        assert result["run_id"] == "run-unseen-rest"
        assert result["synthetic"] is True
        assert result["status"] in {"ok", "insufficient_evidence", "escalated", "error"}
        assert result["payload"]["governance"]["recommendation"] in {
            "recommend_for_review",
            "no_recommendation",
            "escalate",
        }
        # Unseen input is assessed through the same schema/rules and produces evidence.
        assert result["escalations"] or result["findings"]

        malformed = client.post("/api/v1/assessment", json={"dataset_id": "../secrets"})
        assert malformed.status_code in {400, 404, 422}
        body = malformed.json()
        assert body["error_code"] in {"dataset_not_found", "validation_error"}
        assert "api_key" not in str(body).lower()

        bad_schema = client.post("/api/v1/assessment", json={"pack": {"pack_id": ""}})
        assert bad_schema.status_code == 422
        bad_body = bad_schema.json()
        assert bad_body["error_code"] == "validation_error"


def test_document_upload_endpoint_ingests_safe_file(tmp_path) -> None:
    with _client(tmp_path) as client:
        files = {
            "file": (
                "quote.txt",
                b"Supplier: SUP-X\nUnit Price: 100 USD\nLead Time: 4 weeks\n",
                "text/plain",
            )
        }
        response = client.post("/api/v1/documents/upload", files=files)
        assert response.status_code == 200
        body = response.json()
        assert body["synthetic"] is False
        assert body["evidence_count"] > 0
        assert body["document"]["title"]
        assert body["document"]["pages"]
        assert body["filename"] == "quote.txt"


_STAGE2_DOCUMENTS = (
    Path(__file__).resolve().parents[2] / "datasets/synthetic/stage2-complete/documents.json"
)


@pytest.mark.parametrize(
    ("document_id", "old", "new", "supplier", "ranking_first"),
    [
        (None, "", "", "SUP-COBALT", "SUP-BEACON"),
        (
            "DOC-QUOTE-ATLAS-101",
            "unit price USD 240,000.00",
            "unit price USD 20,000.00",
            "SUP-COBALT",
            "SUP-ATLAS",
        ),
        (
            "DOC-QUOTE-ATLAS-101",
            "Delivery: 18 weeks",
            "Delivery: 12 weeks",
            "SUP-ATLAS",
            "SUP-BEACON",
        ),
        (
            "DOC-SUBMITTAL-COBALT-101",
            "Offered value: 550 kVA",
            "Offered value: 400 kVA",
            None,
            "SUP-BEACON",
        ),
    ],
)
def test_uploaded_text_changes_assessment(
    tmp_path, document_id, old, new, supplier, ranking_first
) -> None:
    documents = json.loads(_STAGE2_DOCUMENTS.read_text(encoding="utf-8"))
    with _client(tmp_path) as client:
        uploaded = []
        for doc in documents:
            source = doc["pages"][0]["text"]
            if doc["document_id"] == document_id:
                assert old in source
                source = source.replace(old, new)
            filename = f"synthetic-{doc['document_type']}-{doc['document_id']}.txt"
            response = client.post(
                "/api/v1/documents/upload",
                files={"file": (filename, source.encode(), "text/plain")},
            )
            assert response.status_code == 200
            uploaded.append(response.json()["document"])
        response = client.post("/api/v1/assessment", json={"documents": uploaded})

    assert response.status_code == 200
    result = response.json()
    assert result["synthetic"] is False
    assert result["payload"]["governance"]["recommended_supplier_id"] == supplier
    assert result["payload"]["bid_leveling"]["ranking"][0] == ranking_first


def test_explicit_empty_document_assessment_cannot_use_dataset(tmp_path) -> None:
    with _client(tmp_path) as client:
        response = client.post("/api/v1/assessment", json={"documents": []})

    assert response.status_code == 200
    result = response.json()
    assert result["synthetic"] is False
    assert result["status"] == "insufficient_evidence"
    assert result["payload"]["governance"]["recommended_supplier_id"] is None
    assert result["payload"]["input_issues"]


def test_custom_metadata_cannot_supply_extraction_telemetry(tmp_path) -> None:
    pack = {
        "pack_id": "synthetic-client-metadata",
        "title": "Synthetic client metadata",
        "synthetic": True,
        "metadata": {
            "source_mode": "uploaded_documents",
            "extraction_telemetry": {"model_calls": 9},
        },
    }
    with _client(tmp_path) as client:
        response = client.post("/api/v1/assessment", json={"pack": pack})

    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "insufficient_evidence"
    assert result["telemetry"]["model_calls"] == 0
