"""Tests for schemas helpers and FPS-invariant config defaults."""

from annotator.schemas import PipelineConfig, seconds_to_frames


class TestSecondsToFrames:
    def test_50fps_matches_old_defaults(self):
        assert seconds_to_frames(0.3, 50) == 15
        assert seconds_to_frames(0.2, 50) == 10
        assert seconds_to_frames(0.14, 50) == 7

    def test_low_fps(self):
        assert seconds_to_frames(0.3, 15) == 4
        assert seconds_to_frames(0.2, 15) == 3
        assert seconds_to_frames(0.5, 15) == 7

    def test_high_fps(self):
        assert seconds_to_frames(0.3, 60) == 18
        assert seconds_to_frames(0.5, 60) == 30

    def test_floor_clamp(self):
        assert seconds_to_frames(0.001, 10) == 1  # default floor=1
        assert seconds_to_frames(0.001, 10, floor=0) == 0
        assert seconds_to_frames(0.0, 30, floor=0) == 0

    def test_zero_seconds_with_default_floor(self):
        assert seconds_to_frames(0.0, 30) == 1


class TestPipelineConfigDefaults:
    def test_default_config_at_50fps(self):
        cfg = PipelineConfig()
        fps = 50.0
        assert seconds_to_frames(cfg.pelt_speed_min_seconds, fps) == 15
        assert seconds_to_frames(cfg.pelt_gripper_min_seconds, fps) == 10
        assert seconds_to_frames(cfg.speed_smoothing_seconds, fps, floor=0) == 7

    def test_default_config_at_30fps(self):
        cfg = PipelineConfig()
        fps = 30.0
        assert seconds_to_frames(cfg.min_segment_seconds, fps) == 15

    def test_new_fields_have_expected_defaults(self):
        cfg = PipelineConfig()
        assert cfg.bookend_offset_seconds == 0.13
        assert cfg.consensus_low_threshold == 0.6
        assert cfg.consensus_qc_flag_pct == 0.20
        assert cfg.prune_score_threshold == 0.8
        assert cfg.prune_distinctiveness_near_event == 0.1
        assert cfg.prune_distinctiveness_same_phase == 0.9
        assert cfg.prune_distinctiveness_default == 0.5
        assert cfg.merge_uniqueness_threshold == 0.3
        assert cfg.segment_stability_std_scale == 0.2
        assert cfg.narration_synthesis_temperature == 0.1
        assert cfg.narration_per_segment_max_output_tokens == 256

    def test_new_weight_dict_defaults(self):
        cfg = PipelineConfig()
        assert cfg.prune_weights == {
            "tier_weakness": 0.35,
            "voter_isolation": 0.30,
            "local_distinctiveness": 0.35,
        }
        assert cfg.merge_weights == {
            "boundary_weakness": 0.40,
            "motion_similarity": 0.35,
            "event_similarity": 0.25,
        }
        assert cfg.segment_confidence_weights == {
            "boundary": 0.55,
            "agreement": 0.30,
            "stability": 0.15,
        }
        assert cfg.segment_confidence_penalties == {
            "weak_boundary_side": 0.06,
            "candidate_boundary_side": 0.04,
        }

    def test_custom_values_accepted(self):
        cfg = PipelineConfig(
            prune_score_threshold=0.5,
            narration_synthesis_temperature=0.4,
            narration_per_segment_max_output_tokens=512,
        )
        assert cfg.prune_score_threshold == 0.5
        assert cfg.narration_synthesis_temperature == 0.4
        assert cfg.narration_per_segment_max_output_tokens == 512

    def test_override_weight_dict(self):
        custom_weights = {
            "tier_weakness": 0.5,
            "voter_isolation": 0.2,
            "local_distinctiveness": 0.3,
        }
        cfg = PipelineConfig(prune_weights=custom_weights)
        assert cfg.prune_weights == custom_weights
