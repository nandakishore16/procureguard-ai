"""Bundled synthetic dataset discovery routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from procureguard.api.deps import get_app_settings
from procureguard.config import Settings
from procureguard.schemas.api import DatasetInfo, DatasetListResponse
from procureguard.services.dataset import list_synthetic_datasets

router = APIRouter(prefix="/api/v1", tags=["Datasets"])


@router.get(
    "/datasets",
    response_model=DatasetListResponse,
    summary="List bundled procurement datasets",
    description=(
        "Lists bundled synthetic procurement packs. Every entry is explicitly labeled "
        "synthetic and is not represented as real supplier or project data."
    ),
)
async def list_datasets(
    settings: Settings = Depends(get_app_settings),
) -> DatasetListResponse:
    """Return metadata for each bundled dataset."""
    entries = list_synthetic_datasets(settings.datasets_dir)
    return DatasetListResponse(datasets=[DatasetInfo.model_validate(entry) for entry in entries])
