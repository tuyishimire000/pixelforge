"""Tests for the shared work distribution service."""

from core.services.work_distribution import (
    DistributableItem,
    distribute_round_robin,
)


class TestDistributeRoundRobin:
    """Unit tests for distribute_round_robin — pure function, no DB needed."""

    def test_empty_items(self):
        result = distribute_round_robin(items=[], assignee_ids=["a", "b"])
        assert result.total_distributed == 0
        assert result.total_unassignable == 0
        assert result.assignments == []

    def test_empty_assignees(self):
        items = [DistributableItem(id="ep1"), DistributableItem(id="ep2")]
        result = distribute_round_robin(items=items, assignee_ids=[])
        assert result.total_distributed == 0
        assert result.total_unassignable == 2

    def test_basic_round_robin(self):
        items = [DistributableItem(id=f"ep{i}") for i in range(4)]
        result = distribute_round_robin(items=items, assignee_ids=["a", "b"])
        assert result.total_distributed == 4
        assert result.per_assignee["a"] == 2
        assert result.per_assignee["b"] == 2

    def test_uneven_distribution(self):
        items = [DistributableItem(id=f"ep{i}") for i in range(5)]
        result = distribute_round_robin(items=items, assignee_ids=["a", "b"])
        assert result.total_distributed == 5
        # One gets 3, other gets 2
        counts = sorted(result.per_assignee.values())
        assert counts == [2, 3]

    def test_min_count_balancing_with_existing(self):
        """Assignee 'b' already has 3, so new items go to 'a' first."""
        items = [DistributableItem(id=f"ep{i}") for i in range(2)]
        result = distribute_round_robin(
            items=items,
            assignee_ids=["a", "b"],
            existing_counts={"a": 0, "b": 3},
        )
        assert result.total_distributed == 2
        # Both should go to 'a' since they have fewer
        assert result.per_assignee.get("a", 0) == 2
        assert result.per_assignee.get("b", 0) == 0

    def test_self_review_prevention(self):
        items = [
            DistributableItem(id="ep1", operator_id="a"),
            DistributableItem(id="ep2", operator_id="b"),
            DistributableItem(id="ep3", operator_id="a"),
        ]
        result = distribute_round_robin(
            items=items,
            assignee_ids=["a", "b"],
            prevent_self_review=True,
        )
        assert result.total_distributed == 3
        # ep1 (operator=a) must go to b
        assert result.assignments[0].assignee_id == "b"
        # ep2 (operator=b) must go to a
        assert result.assignments[1].assignee_id == "a"
        # ep3 (operator=a) must go to b
        assert result.assignments[2].assignee_id == "b"

    def test_self_review_unassignable(self):
        """Single assignee who is also the operator → unassignable."""
        items = [DistributableItem(id="ep1", operator_id="a")]
        result = distribute_round_robin(
            items=items,
            assignee_ids=["a"],
            prevent_self_review=True,
        )
        assert result.total_distributed == 0
        assert result.total_unassignable == 1

    def test_self_review_disabled(self):
        """When prevention is off, assignee can review own episodes."""
        items = [DistributableItem(id="ep1", operator_id="a")]
        result = distribute_round_robin(
            items=items,
            assignee_ids=["a"],
            prevent_self_review=False,
        )
        assert result.total_distributed == 1
        assert result.assignments[0].assignee_id == "a"

    def test_max_concurrent_per_user(self):
        items = [DistributableItem(id=f"ep{i}") for i in range(5)]
        result = distribute_round_robin(
            items=items,
            assignee_ids=["a", "b"],
            max_concurrent_per_user=2,
        )
        # Each can only take 2, so only 4 distributed, 1 unassignable
        assert result.total_distributed == 4
        assert result.total_unassignable == 1
        assert result.per_assignee.get("a", 0) <= 2
        assert result.per_assignee.get("b", 0) <= 2

    def test_max_concurrent_with_existing(self):
        """'a' already has 2, max is 3, so 'a' can take 1 more."""
        items = [DistributableItem(id=f"ep{i}") for i in range(3)]
        result = distribute_round_robin(
            items=items,
            assignee_ids=["a", "b"],
            existing_counts={"a": 2, "b": 0},
            max_concurrent_per_user=3,
        )
        assert result.total_distributed == 3
        assert result.per_assignee.get("a", 0) == 1  # Can only take 1 more
        assert result.per_assignee.get("b", 0) == 2

    def test_single_assignee(self):
        items = [DistributableItem(id=f"ep{i}") for i in range(3)]
        result = distribute_round_robin(items=items, assignee_ids=["only"])
        assert result.total_distributed == 3
        assert result.per_assignee["only"] == 3

    def test_no_operator_id_with_self_review_prevention(self):
        """Items without operator_id are always assignable."""
        items = [DistributableItem(id="ep1", operator_id=None)]
        result = distribute_round_robin(
            items=items,
            assignee_ids=["a"],
            prevent_self_review=True,
        )
        assert result.total_distributed == 1

    def test_many_assignees_few_items(self):
        items = [DistributableItem(id="ep1")]
        result = distribute_round_robin(
            items=items,
            assignee_ids=["a", "b", "c", "d"],
        )
        assert result.total_distributed == 1
        assert len(result.per_assignee) == 1

    def test_assignment_results_contain_correct_ids(self):
        items = [
            DistributableItem(id="ep1"),
            DistributableItem(id="ep2"),
        ]
        result = distribute_round_robin(items=items, assignee_ids=["x"])
        assert len(result.assignments) == 2
        assert result.assignments[0].item_id == "ep1"
        assert result.assignments[0].assignee_id == "x"
        assert result.assignments[1].item_id == "ep2"
        assert result.assignments[1].assignee_id == "x"
