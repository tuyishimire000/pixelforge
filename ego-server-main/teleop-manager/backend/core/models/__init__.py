"""SQLAlchemy declarative base and model imports.

Import order is FK-dependency-ordered: leaf tables first, tables with FKs after
their FK targets. This order is required to avoid SQLAlchemy mapper initialization
race conditions. Do NOT reorder.

All services must import models from `core.models` (this package), never from
individual domain model files — that guarantees this __init__.py runs first
and Base is fully initialized before any model subclass is registered.

Domain model files themselves must use `from core.base.model import Base` to
avoid circular imports (importing from core.models.base would still trigger
this __init__.py due to Python's package initialization behavior).
"""
from core.base.model import Base  # noqa: F401


# FK graph (derived from direct source analysis 2026-02-21):
#   users         -> no FKs (leaf)
#   camera_module -> no FKs (leaf)
#   invitation    -> users.id
#   password_reset -> users.id
#   sessions      -> users.id
#   station       -> users.id (approved_by_id); station_events -> stations.id
#   task          -> models.id (task.model_id); model -> users.id
#   vocabulary    -> users.id; task_vocabulary -> tasks.id + vocabularies.id
#   collection    -> tasks.id, users.id, stations.id
#   episode       -> task_collections.id, stations.id, users.id
#   trial         -> task_collections.id, episodes.id, stations.id, users.id, models.id
#   upload        -> episodes.id, stations.id; qc_result -> episodes.id, users.id
#   collection_operator -> task_collections.id, users.id
#   task_dataset  -> tasks.id
#   saved_robot_config -> users.id
#   config_change -> users.id
#   qc_assignment -> task_collections.id, qc_results.id, users.id
#   annotation    -> episodes.id, vocabularies.id, users.id
#   annotation_assignment -> episodes.id, tasks.id, users.id
#   ensemble_run  -> episodes.id, users.id

from core.domains.user.model import User, Session  # noqa: E402, F401
from core.domains.invitation.model import Invitation  # noqa: E402, F401
from core.domains.password_reset.model import PasswordReset  # noqa: E402, F401
from core.domains.facility.model import Facility  # noqa: E402, F401
from core.domains.station.model import Station, StationEvent  # noqa: E402, F401
from core.domains.task.model import Task, Model  # noqa: E402, F401
from core.domains.collection.model import TaskCollection  # noqa: E402, F401
from core.domains.episode.model import Episode  # noqa: E402, F401
from core.domains.trial.model import Trial  # noqa: E402, F401
from core.domains.upload.model import DatasetUpload, QcResult  # noqa: E402, F401
from core.domains.collection_operator.model import CollectionOperator  # noqa: E402, F401
from core.domains.task_dataset.model import TaskDataset  # noqa: E402, F401
from core.domains.dataset_episode.model import DatasetEpisode  # noqa: E402, F401
from core.domains.camera_module.model import CameraModule  # noqa: E402, F401
from core.domains.saved_robot_config.model import SavedRobotConfig  # noqa: E402, F401
from core.domains.config_change.model import ConfigChange  # noqa: E402, F401
from core.domains.qc.model import QcAssignment  # noqa: E402, F401
from core.domains.vocabulary.model import Vocabulary, TaskVocabulary  # noqa: E402, F401
from core.domains.annotation.model import Annotation, AnnotationAssignment  # noqa: E402, F401
from core.domains.ensemble_run.model import EnsembleRun  # noqa: E402, F401
from core.domains.ingestion.model import IngestionJob  # noqa: E402, F401
from core.domains.ego_dataset.model import EgoDataset  # noqa: E402, F401
from core.domains.ego_episode.model import EgoEpisode  # noqa: E402, F401
from core.domains.ego_segment.model import EgoSegment  # noqa: E402, F401
from core.domains.ego_showcase.model import EgoShowcaseAccess  # noqa: E402, F401
from core.domains.shift_schedule.model import (  # noqa: E402, F401
    ShiftTemplate, ShiftTemplateEntry, ShiftAssignment,
    ShiftCollectionLink, ShiftPlan, ShiftPlanOperator,
)
