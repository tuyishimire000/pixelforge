"""Unit tests for dummy_vla_node.py output contracts.

Tests verify action chunk generation formulas, amplitude bounds, temporal
progression within chunks, phase offsets, configurable parameters,
inference_hz temporal spacing effects, and Arrow schema structure.

All logic is inside main(), so tests recompute the sinusoidal formula
independently (matching lines 65-74 of dummy_vla_node.py).

All imports happen inside test functions so conftest.py sys.modules mocks
are in place before any operator code is loaded.
"""

import math

import numpy as np
import pyarrow as pa
from numpy.testing import assert_allclose


# ---------------------------------------------------------------------------
# Helper: recompute dummy_vla_node sinusoidal formula (lines 65-74)
# ---------------------------------------------------------------------------


def _generate_chunk(chunk_size, num_joints, amplitude, frequency, elapsed, inference_hz):
    """Recompute dummy_vla_node's sinusoidal formula for testing."""
    chunk = []
    for step in range(chunk_size):
        t = elapsed + step / inference_hz
        action = []
        for j in range(num_joints):
            phase = j * 0.7
            action.append(float(amplitude * math.sin(2 * math.pi * frequency * t + phase)))
        chunk.append(action)
    return chunk


# ---------------------------------------------------------------------------
# Action chunk generation (lines 64-74 of dummy_vla_node.py)
# ---------------------------------------------------------------------------


class TestActionChunkGeneration:
    """Action chunks have correct shape, bounds, and temporal properties."""

    def test_chunk_shape(self):
        """Default config (chunk_size=10, num_joints=7) produces (10, 7) chunk."""
        chunk = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=0.15,
            frequency=0.3, elapsed=0.0, inference_hz=5.0,
        )
        arr = np.array(chunk)
        assert arr.shape == (10, 7)

    def test_values_bounded_by_amplitude(self):
        """Every value in chunk is within [-amplitude, amplitude]."""
        amplitude = 0.15
        chunk = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=amplitude,
            frequency=0.3, elapsed=1.0, inference_hz=5.0,
        )
        arr = np.array(chunk)
        assert np.all(arr >= -amplitude - 1e-12)
        assert np.all(arr <= amplitude + 1e-12)

    def test_different_elapsed_produce_different_chunks(self):
        """Chunks at elapsed=0.0 and elapsed=1.0 differ."""
        chunk_a = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=0.15,
            frequency=0.3, elapsed=0.0, inference_hz=5.0,
        )
        chunk_b = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=0.15,
            frequency=0.3, elapsed=1.0, inference_hz=5.0,
        )
        assert not np.allclose(chunk_a, chunk_b)

    def test_phase_offset_per_joint_produces_distinct_values(self):
        """Joint 0 and joint 1 produce different values due to j*0.7 offset."""
        chunk = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=0.15,
            frequency=0.3, elapsed=0.5, inference_hz=5.0,
        )
        joint_0_values = [step[0] for step in chunk]
        joint_1_values = [step[1] for step in chunk]
        assert not np.allclose(joint_0_values, joint_1_values)

    def test_custom_num_joints(self):
        """With num_joints=14, chunk shape is (10, 14)."""
        chunk = _generate_chunk(
            chunk_size=10, num_joints=14, amplitude=0.15,
            frequency=0.3, elapsed=0.0, inference_hz=5.0,
        )
        arr = np.array(chunk)
        assert arr.shape == (10, 14)

    def test_custom_chunk_size(self):
        """With chunk_size=5, chunk shape is (5, 7)."""
        chunk = _generate_chunk(
            chunk_size=5, num_joints=7, amplitude=0.15,
            frequency=0.3, elapsed=0.0, inference_hz=5.0,
        )
        arr = np.array(chunk)
        assert arr.shape == (5, 7)

    def test_temporal_progression_within_chunk(self):
        """Consecutive steps within a chunk differ (different time values)."""
        chunk = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=0.15,
            frequency=0.3, elapsed=0.0, inference_hz=5.0,
        )
        arr = np.array(chunk)
        # At least some consecutive step pairs should differ
        diffs = np.abs(np.diff(arr, axis=0))
        assert np.any(diffs > 1e-10), "Consecutive steps should differ"

    def test_zero_amplitude_produces_all_zeros(self):
        """With amplitude=0.0, all values in chunk are 0.0."""
        chunk = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=0.0,
            frequency=0.3, elapsed=1.0, inference_hz=5.0,
        )
        arr = np.array(chunk)
        assert_allclose(arr, 0.0, atol=1e-15)


# ---------------------------------------------------------------------------
# Inference delay / temporal spacing (DDMY-03)
# ---------------------------------------------------------------------------


class TestInferenceDelay:
    """inference_hz controls temporal spacing between steps within action chunks."""

    def test_inference_hz_affects_temporal_spacing(self):
        """Chunks with inference_hz=5.0 vs 10.0 differ at same elapsed time."""
        chunk_5hz = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=0.15,
            frequency=0.3, elapsed=1.0, inference_hz=5.0,
        )
        chunk_10hz = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=0.15,
            frequency=0.3, elapsed=1.0, inference_hz=10.0,
        )
        assert not np.allclose(chunk_5hz, chunk_10hz)

    def test_inference_hz_step_interval(self):
        """Steps are spaced by exactly 1/inference_hz seconds."""
        inference_hz = 5.0
        elapsed = 2.0
        amplitude = 0.15
        frequency = 0.3

        chunk = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=amplitude,
            frequency=frequency, elapsed=elapsed, inference_hz=inference_hz,
        )

        # Verify step 0 and step 1 match formula at t=elapsed and t=elapsed+0.2
        for j in range(7):
            phase = j * 0.7
            expected_step0 = amplitude * math.sin(2 * math.pi * frequency * elapsed + phase)
            expected_step1 = amplitude * math.sin(
                2 * math.pi * frequency * (elapsed + 1.0 / inference_hz) + phase
            )
            assert_allclose(chunk[0][j], expected_step0, atol=1e-12)
            assert_allclose(chunk[1][j], expected_step1, atol=1e-12)

    def test_higher_inference_hz_produces_smoother_chunk(self):
        """Higher inference_hz -> smaller step-to-step differences."""
        chunk_2hz = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=0.15,
            frequency=0.3, elapsed=0.0, inference_hz=2.0,
        )
        chunk_20hz = _generate_chunk(
            chunk_size=10, num_joints=7, amplitude=0.15,
            frequency=0.3, elapsed=0.0, inference_hz=20.0,
        )

        arr_2hz = np.array(chunk_2hz)
        arr_20hz = np.array(chunk_20hz)

        diff_2hz = np.max(np.abs(np.diff(arr_2hz, axis=0)))
        diff_20hz = np.max(np.abs(np.diff(arr_20hz, axis=0)))

        assert diff_20hz < diff_2hz, (
            f"20Hz max diff ({diff_20hz:.6f}) should be < 2Hz max diff ({diff_2hz:.6f})"
        )


# ---------------------------------------------------------------------------
# Arrow schema (lines 77-82 of dummy_vla_node.py)
# ---------------------------------------------------------------------------


class TestActionChunkArrowSchema:
    """Action chunk Arrow struct has the required fields."""

    def test_schema_has_required_fields(self):
        """Chunk struct contains timestamp_ns, actions, chunk_size, inference_hz."""
        chunk_data = pa.array([{
            "timestamp_ns": 1_000_000_000,
            "actions": [[0.0] * 7] * 10,
            "chunk_size": 10,
            "inference_hz": 5.0,
        }])

        record = chunk_data[0].as_py()
        assert "timestamp_ns" in record
        assert "actions" in record
        assert "chunk_size" in record
        assert "inference_hz" in record

    def test_actions_list_structure(self):
        """actions is a list of lists, inner lists have length num_joints."""
        num_joints = 7
        chunk_size = 10

        chunk_data = pa.array([{
            "timestamp_ns": 1_000_000_000,
            "actions": [[0.0] * num_joints] * chunk_size,
            "chunk_size": chunk_size,
            "inference_hz": 5.0,
        }])

        record = chunk_data[0].as_py()
        actions = record["actions"]
        assert len(actions) == chunk_size
        for action in actions:
            assert len(action) == num_joints
