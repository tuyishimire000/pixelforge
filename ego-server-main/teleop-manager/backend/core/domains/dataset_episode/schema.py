"""DatasetEpisode schemas."""
from datetime import datetime

from pydantic import BaseModel


class DatasetEpisodeResponse(BaseModel):
    id: str
    dataset_id: str
    episode_id: str
    dataset_index: int
    source_prefix: str
    source_ep_index: int
    frame_count: int
    duration_secs: float
    parquet_synced: bool
    videos_synced: bool
    created_at: datetime

    model_config = {"from_attributes": True}
