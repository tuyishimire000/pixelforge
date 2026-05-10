"""Repository layer -- single import point for all 25 repository classes.

Usage::

    from core.repository import UserRepo, EpisodeRepo, ...
"""
from core.domains.user.repository import UserRepo, SessionRepo
from core.domains.station.repository import StationRepo, StationEventRepo
from core.domains.task.repository import TaskRepo, ModelRepo
from core.domains.collection.repository import CollectionRepo
from core.domains.collection_operator.repository import CollectionOperatorRepo
from core.domains.episode.repository import EpisodeRepo
from core.domains.trial.repository import TrialRepo
from core.domains.upload.repository import DatasetUploadRepo, QcResultRepo
from core.domains.invitation.repository import InvitationRepo
from core.domains.password_reset.repository import PasswordResetRepo
from core.domains.qc.repository import QcAssignmentRepo
from core.domains.annotation.repository import AnnotationRepo, AnnotationAssignmentRepo
from core.domains.vocabulary.repository import VocabularyRepo, TaskVocabularyRepo
from core.domains.ensemble_run.repository import EnsembleRunRepo
from core.domains.task_dataset.repository import TaskDatasetRepo
from core.domains.dataset_episode.repository import DatasetEpisodeRepo
from core.domains.camera_module.repository import CameraModuleRepo
from core.domains.saved_robot_config.repository import SavedRobotConfigRepo
from core.domains.config_change.repository import ConfigChangeRepo
from core.domains.ingestion.repository import IngestionJobRepo
from core.domains.facility.repository import FacilityRepo
from core.domains.ego_dataset.repository import EgoDatasetRepo
from core.domains.ego_episode.repository import EgoEpisodeRepo
from core.domains.ego_segment.repository import EgoSegmentRepo
from core.domains.ego_showcase.repository import EgoShowcaseAccessRepo
from core.domains.shift_schedule.repository import (
    ShiftTemplateRepo, ShiftTemplateEntryRepo, ShiftAssignmentRepo,
    ShiftCollectionLinkRepo, ShiftPlanRepo, ShiftPlanOperatorRepo,
)

__all__ = [
    "UserRepo",
    "SessionRepo",
    "StationRepo",
    "StationEventRepo",
    "TaskRepo",
    "ModelRepo",
    "CollectionRepo",
    "CollectionOperatorRepo",
    "EpisodeRepo",
    "TrialRepo",
    "DatasetUploadRepo",
    "QcResultRepo",
    "InvitationRepo",
    "PasswordResetRepo",
    "QcAssignmentRepo",
    "AnnotationRepo",
    "AnnotationAssignmentRepo",
    "VocabularyRepo",
    "TaskVocabularyRepo",
    "EnsembleRunRepo",
    "TaskDatasetRepo",
    "DatasetEpisodeRepo",
    "CameraModuleRepo",
    "SavedRobotConfigRepo",
    "ConfigChangeRepo",
    "IngestionJobRepo",
    "FacilityRepo",
    "EgoDatasetRepo",
    "EgoEpisodeRepo",
    "EgoSegmentRepo",
    "EgoShowcaseAccessRepo",
    "ShiftTemplateRepo",
    "ShiftTemplateEntryRepo",
    "ShiftAssignmentRepo",
    "ShiftCollectionLinkRepo",
    "ShiftPlanRepo",
    "ShiftPlanOperatorRepo",
]
