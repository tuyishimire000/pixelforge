"""Model schemas."""
from datetime import datetime

from pydantic import BaseModel, model_validator


class ModelCreate(BaseModel):
    name: str
    version: str | None = None
    description: str | None = None
    checkpoint_path: str | None = None
    model_type: str
    checkpoint_source: str = "minio"
    hf_repo_id: str | None = None
    hf_revision: str | None = None
    checkpoint_sha256: str | None = None
    checkpoint_size_bytes: int | None = None
    config: dict | None = None
    min_vram_mb: int | None = None
    tags: list[str] | None = None
    input_shape: dict | None = None
    output_shape: dict | None = None

    @model_validator(mode="after")
    def validate_checkpoint_location(self):
        if self.checkpoint_source == "minio" and not self.checkpoint_path:
            raise ValueError("checkpoint_path is required when checkpoint_source is 'minio'")
        if self.checkpoint_source == "huggingface" and not self.hf_repo_id:
            raise ValueError("hf_repo_id is required when checkpoint_source is 'huggingface'")
        return self


class ModelUpdate(BaseModel):
    name: str | None = None
    version: str | None = None
    description: str | None = None
    checkpoint_path: str | None = None
    model_type: str | None = None
    checkpoint_source: str | None = None
    hf_repo_id: str | None = None
    hf_revision: str | None = None
    checkpoint_sha256: str | None = None
    checkpoint_size_bytes: int | None = None
    config: dict | None = None
    min_vram_mb: int | None = None
    tags: list[str] | None = None
    input_shape: dict | None = None
    output_shape: dict | None = None
    is_active: bool | None = None


class ModelResponse(BaseModel):
    id: str
    name: str
    version: str | None = None
    description: str | None = None
    checkpoint_path: str | None = None
    model_type: str
    checkpoint_source: str = "minio"
    hf_repo_id: str | None = None
    hf_revision: str | None = None
    checkpoint_sha256: str | None = None
    checkpoint_size_bytes: int | None = None
    config: dict | None = None
    min_vram_mb: int | None = None
    tags: list[str] | None = None
    input_shape: dict | None = None
    output_shape: dict | None = None
    is_active: bool = True
    created_by: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}
