"""Unit tests for api.services.config_audit — _summarize_diff and log_config_change."""

from core.domains.config_change.utils import _summarize_diff, log_config_change
from core.models import ConfigChange


# ---------------------------------------------------------------------------
# _summarize_diff
# ---------------------------------------------------------------------------


class TestSummarizeDiff:
    """Tests for the pure _summarize_diff helper."""

    def test_config_created(self):
        """None -> dict transition returns 'Config created'."""
        result = _summarize_diff(None, {"robot_type": "single_arm"})
        assert result == "Config created"

    def test_config_removed(self):
        """dict -> None transition returns 'Config removed'."""
        result = _summarize_diff({"robot_type": "single_arm"}, None)
        assert result == "Config removed"

    def test_both_none(self):
        """None -> None returns 'No change'."""
        result = _summarize_diff(None, None)
        assert result == "No change"

    def test_no_changes_returns_no_visible(self):
        """Identical dicts return 'No visible changes'."""
        result = _summarize_diff({"a": 1}, {"a": 1})
        assert result == "No visible changes"

    def test_key_value_change(self):
        """Changed key value is reflected in summary."""
        result = _summarize_diff({"arm_dof": 6}, {"arm_dof": 7})
        assert "arm_dof" in result
        assert "6" in result
        assert "7" in result

    def test_cameras_count_change(self):
        """Different camera list lengths produce count-based summary."""
        old = {"cameras": [{"name": "top"}]}
        new = {"cameras": [{"name": "top"}, {"name": "wrist"}]}
        result = _summarize_diff(old, new)
        assert "cameras" in result
        assert "1" in result
        assert "2" in result

    def test_cameras_same_count_modified(self):
        """Same-length camera lists with different content produce 'cameras: modified'."""
        old = {"cameras": [{"name": "top"}]}
        new = {"cameras": [{"name": "wrist"}]}
        result = _summarize_diff(old, new)
        assert "cameras: modified" in result

    def test_multiple_changes_joined(self):
        """Multiple changed keys are joined with '; '."""
        result = _summarize_diff(
            {"arm_dof": 6, "robot_type": "single_arm"},
            {"arm_dof": 7, "robot_type": "bimanual"},
        )
        assert "; " in result


# ---------------------------------------------------------------------------
# log_config_change
# ---------------------------------------------------------------------------


class TestLogConfigChange:
    """Tests for the async log_config_change function (uses db_session)."""

    async def test_returns_none_when_equal(self, db_session):
        """Equal configs produce no ConfigChange."""
        config = {"robot_type": "single_arm", "arm_dof": 6}
        result = await log_config_change(
            db_session,
            entity_type="task",
            entity_id="task-001",
            previous_config=config,
            new_config=config,
        )
        assert result is None

    async def test_creates_change_when_different(self, db_session, seeded_users):
        """Different configs produce a ConfigChange with correct fields."""
        old = {"arm_dof": 6}
        new = {"arm_dof": 7}
        result = await log_config_change(
            db_session,
            entity_type="task",
            entity_id="task-002",
            previous_config=old,
            new_config=new,
            changed_by=seeded_users["admin"]["id"],
        )
        assert isinstance(result, ConfigChange)
        assert result.previous_config == old
        assert result.new_config == new

    async def test_populates_change_summary(self, db_session):
        """change_summary is populated via _summarize_diff."""
        result = await log_config_change(
            db_session,
            entity_type="task",
            entity_id="task-003",
            previous_config=None,
            new_config={"robot_type": "single_arm"},
        )
        assert result is not None
        assert result.change_summary == "Config created"

    async def test_entity_type_and_id_set(self, db_session, seeded_users):
        """entity_type, entity_id, and changed_by are correctly set."""
        user_id = seeded_users["admin"]["id"]
        result = await log_config_change(
            db_session,
            entity_type="task",
            entity_id="task-004",
            previous_config={"a": 1},
            new_config={"a": 2},
            changed_by=user_id,
        )
        assert result is not None
        assert result.entity_type == "task"
        assert result.entity_id == "task-004"
        assert result.changed_by == user_id
