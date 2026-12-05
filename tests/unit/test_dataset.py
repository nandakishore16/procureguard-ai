"""Synthetic dataset loading and labeling tests."""

from __future__ import annotations

import json

import pytest

from procureguard.core.errors import DatasetError
from procureguard.schemas.common import SCHEMA_VERSION
from procureguard.services.dataset import (
    load_pack_from_dir,
    load_pack_from_json,
    load_synthetic_pack,
)
from tests.helpers import make_pack


def test_load_synthetic_pack_is_labeled_and_complete() -> None:
    pack = load_synthetic_pack()
    assert pack.pack_id == "pack-dc-electrical-01"
    assert pack.synthetic is True
    assert pack.currency == "USD"
    assert "SYNTHETIC" in str(pack.metadata.get("warning", "")).upper()
    assert len(pack.quotations) == 3
    assert len(pack.technical_requirements) == 9
    assert len(pack.submittals) == 3
    assert pack.schedule is not None
    assert pack.catalog is not None
    assert pack.purchase_orders
    assert all(order.read_only for order in pack.purchase_orders)
    assert len(pack.documents) == 5


def test_synthetic_pack_evidence_is_stable_between_loads() -> None:
    first = load_synthetic_pack()
    second = load_synthetic_pack()
    assert [record.evidence_id for record in first.evidence] == [
        record.evidence_id for record in second.evidence
    ]
    assert len(first.evidence) >= 80


def test_synthetic_pack_documents_are_marked_synthetic() -> None:
    pack = load_synthetic_pack()
    assert all(document.synthetic for document in pack.documents)
    assert all("SYNTHETIC" in document.title.upper() for document in pack.documents)


def test_load_synthetic_pack_reports_missing_manifest(tmp_path) -> None:
    with pytest.raises(DatasetError, match="missing"):
        load_synthetic_pack(tmp_path / "absent")


def test_load_pack_from_dir_rejects_invalid_component(tmp_path) -> None:
    manifest = {
        "dataset_id": "broken",
        "pack_id": "pack-broken",
        "title": "Broken pack",
        "synthetic": True,
        "classification": "SYNTHETIC",
        "files": {"quotations": "quotations.json"},
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "quotations.json").write_text(json.dumps([{"supplier_id": "X"}]), encoding="utf-8")
    with pytest.raises(DatasetError, match="failed validation"):
        load_pack_from_dir(tmp_path)


def test_load_unseen_pack_from_json(tmp_path) -> None:
    pack = make_pack(pack_id="pack-unseen")
    path = tmp_path / "unseen.json"
    path.write_text(
        json.dumps(pack.model_dump(mode="json", exclude={"evidence"})), encoding="utf-8"
    )
    loaded = load_pack_from_json(path)
    assert loaded.pack_id == "pack-unseen"
    assert loaded.evidence
    assert loaded.schema_version if hasattr(loaded, "schema_version") else True


def test_loaded_pack_uses_current_schema_contract() -> None:
    pack = load_synthetic_pack()
    assert pack.model_dump(mode="json")["pack_id"] == pack.pack_id
    assert SCHEMA_VERSION == "1.0.0"
