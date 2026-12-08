"""Load synthetic packs from a manifest and validate unseen JSON packs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from procureguard.config import get_settings
from procureguard.core.errors import DatasetError, ErrorCode
from procureguard.schemas.common import StrictModel
from procureguard.schemas.procurement import (
    ProcurementDocument,
    ProcurementPack,
    ProcurementPackInput,
    ProductCatalog,
    PurchaseOrderRecord,
    RFQDocument,
    SchedulePlan,
    ScopeExclusion,
    SupplierQuotation,
    SupplierSubmittal,
    TechnicalRequirement,
)
from procureguard.services.evidence import normalize_pack


class PackManifest(StrictModel):
    """Manifest for a bundled synthetic procurement pack."""

    dataset_id: str = Field(min_length=1)
    pack_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = ""
    synthetic: bool = True
    classification: str = Field(min_length=1)
    currency: str = "USD"
    files: dict[str, str] = Field(default_factory=dict)
    projects: list[str] = Field(default_factory=list)
    build_from_documents: bool = False


_COMPONENT_MODELS: dict[str, type[BaseModel]] = {
    "rfq": RFQDocument,
    "quotations": list[SupplierQuotation],  # type: ignore[dict-item]
    "technical_requirements": list[TechnicalRequirement],  # type: ignore[dict-item]
    "submittals": list[SupplierSubmittal],  # type: ignore[dict-item]
    "schedule": SchedulePlan,
    "excluded_scope": list[ScopeExclusion],  # type: ignore[dict-item]
    "purchase_orders": list[PurchaseOrderRecord],  # type: ignore[dict-item]
    "catalog": ProductCatalog,
    "documents": list[ProcurementDocument],  # type: ignore[dict-item]
}


def _read_json(path: Path) -> Any:
    if not path.is_file():
        raise DatasetError(
            "pack component file is missing",
            details={"path": str(path)},
        )
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetError(
            "pack component file is not valid JSON",
            details={"path": str(path), "reason": type(exc).__name__},
        ) from exc


def _validate_component(name: str, payload: Any) -> Any:
    try:
        if name == "rfq":
            return RFQDocument.model_validate(payload)
        if name == "quotations":
            return [SupplierQuotation.model_validate(item) for item in payload]
        if name == "technical_requirements":
            return [TechnicalRequirement.model_validate(item) for item in payload]
        if name == "submittals":
            return [SupplierSubmittal.model_validate(item) for item in payload]
        if name == "schedule":
            return SchedulePlan.model_validate(payload)
        if name == "excluded_scope":
            return [ScopeExclusion.model_validate(item) for item in payload]
        if name == "purchase_orders":
            return [PurchaseOrderRecord.model_validate(item) for item in payload]
        if name == "catalog":
            return ProductCatalog.model_validate(payload)
        if name == "documents":
            return [ProcurementDocument.model_validate(item) for item in payload]
    except ValidationError as exc:
        raise DatasetError(
            f"pack component {name!r} failed validation",
            details={"component": name, "errors": exc.errors(include_url=False)},
        ) from exc
    raise DatasetError(
        "unknown pack component",
        details={"component": name, "supported": sorted(_COMPONENT_MODELS)},
    )


def load_pack_from_dir(pack_dir: str | Path) -> ProcurementPack:
    """Load and normalize a pack directory containing ``manifest.json``."""
    resolved = Path(pack_dir)
    manifest_path = resolved / "manifest.json"
    manifest_payload = _read_json(manifest_path)
    try:
        manifest = PackManifest.model_validate(manifest_payload)
    except ValidationError as exc:
        raise DatasetError(
            "dataset manifest failed validation",
            details={"path": str(manifest_path), "errors": exc.errors(include_url=False)},
        ) from exc

    components: dict[str, Any] = {}
    for name, file_name in manifest.files.items():
        components[name] = _validate_component(name, _read_json(resolved / file_name))

    if manifest.build_from_documents:
        documents = components.get("documents", [])
        if not documents:
            raise DatasetError(
                "manifest requests document extraction but supplies no documents",
                details={"path": str(manifest_path)},
            )
        from procureguard.services.pack_builder import build_pack_from_documents

        build = build_pack_from_documents(
            documents,
            pack_id=manifest.pack_id,
            title=manifest.title,
        )
        pack = build.pack
        pack.metadata.update(
            {
                "dataset_id": manifest.dataset_id,
                "classification": manifest.classification,
                "manifest_path": str(manifest_path),
                "projects": manifest.projects,
                "source_mode": "bundled_documents",
                "extraction_status": build.status,
                "extraction_summary": build.summary,
                "extraction_issues": [
                    issue.model_dump(mode="json") for issue in build.issues
                ],
                "warning": (
                    "SYNTHETIC DATA: all vendors, product identifiers, prices, and dates "
                    "are fictional and must not be treated as real supplier data."
                ),
            }
        )
        return pack

    try:
        pack_input = ProcurementPackInput(
            pack_id=manifest.pack_id,
            title=manifest.title,
            description=manifest.description,
            synthetic=manifest.synthetic,
            currency=manifest.currency,
            rfq=components.get("rfq"),
            quotations=components.get("quotations", []),
            technical_requirements=components.get("technical_requirements", []),
            submittals=components.get("submittals", []),
            schedule=components.get("schedule"),
            excluded_scope=components.get("excluded_scope", []),
            purchase_orders=components.get("purchase_orders", []),
            catalog=components.get("catalog"),
            documents=components.get("documents", []),
            metadata={
                "dataset_id": manifest.dataset_id,
                "classification": manifest.classification,
                "manifest_path": str(manifest_path),
                "projects": manifest.projects,
                "warning": (
                    "SYNTHETIC DATA: all vendors, product identifiers, prices, and dates "
                    "are fictional and must not be treated as real supplier data."
                ),
            },
        )
    except ValidationError as exc:
        raise DatasetError(
            "pack failed cross-component validation",
            details={"errors": exc.errors(include_url=False)},
        ) from exc

    return normalize_pack(pack_input)


def load_synthetic_pack(pack_dir: str | Path | None = None) -> ProcurementPack:
    """Load the bundled synthetic data-center electrical pack by default."""
    resolved = (
        Path(pack_dir) if pack_dir is not None else get_settings().datasets_dir / "dc-electrical-01"
    )
    return load_pack_from_dir(resolved)


def list_synthetic_datasets(root: str | Path | None = None) -> list[dict[str, Any]]:
    """List bundled dataset manifests without loading full pack contents."""
    resolved_root = Path(root) if root is not None else get_settings().datasets_dir
    if not resolved_root.is_dir():
        return []
    datasets: list[dict[str, Any]] = []
    for manifest_path in sorted(resolved_root.glob("*/manifest.json")):
        payload = _read_json(manifest_path)
        try:
            manifest = PackManifest.model_validate(payload)
        except ValidationError:
            continue
        datasets.append(
            {
                "dataset_id": manifest.dataset_id,
                "pack_id": manifest.pack_id,
                "slug": manifest_path.parent.name,
                "title": manifest.title,
                "description": manifest.description,
                "synthetic": manifest.synthetic,
                "classification": manifest.classification,
                "currency": manifest.currency,
                "projects": manifest.projects,
                "path": str(manifest_path.parent),
            }
        )
    return datasets


def resolve_dataset_dir(dataset_id: str, root: str | Path | None = None) -> Path:
    """Resolve a dataset slug safely beneath the configured datasets directory."""
    candidate = (dataset_id or "").strip()
    if (
        not candidate
        or candidate in {".", ".."}
        or "/" in candidate
        or "\\" in candidate
        or ":" in candidate
    ):
        raise DatasetError(
            "dataset_id must be a simple directory name",
            details={"dataset_id": dataset_id},
            code=ErrorCode.DATASET_NOT_FOUND,
        )
    resolved_root = (Path(root) if root is not None else get_settings().datasets_dir).resolve()
    resolved = (resolved_root / candidate).resolve()
    if resolved.parent != resolved_root or not (resolved / "manifest.json").is_file():
        raise DatasetError(
            "requested dataset was not found",
            details={"dataset_id": candidate},
            code=ErrorCode.DATASET_NOT_FOUND,
        )
    return resolved


def load_dataset_pack(dataset_id: str, root: str | Path | None = None) -> ProcurementPack:
    """Load a bundled pack by safe dataset slug."""
    return load_pack_from_dir(resolve_dataset_dir(dataset_id, root))


def load_pack_from_json(path: str | Path) -> ProcurementPack:
    """Load an unseen pack from one JSON document and normalize its evidence."""
    resolved = Path(path)
    payload = _read_json(resolved)
    try:
        pack_input = ProcurementPackInput.model_validate(payload)
    except ValidationError as exc:
        raise DatasetError(
            "supplied pack failed validation",
            details={"path": str(resolved), "errors": exc.errors(include_url=False)},
        ) from exc
    return normalize_pack(pack_input)
