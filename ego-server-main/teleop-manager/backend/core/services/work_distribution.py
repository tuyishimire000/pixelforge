"""Shared work distribution service for QC and annotation assignments.

Provides round-robin distribution with min-count balancing, self-review
prevention, and max-concurrent limits. Used by both QC distribute and
annotation distribute endpoints.
"""
import logging
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models import User

logger = logging.getLogger(__name__)


@dataclass
class DistributableItem:
    """An item to be distributed (episode or QC result)."""

    id: str
    operator_id: str | None = None  # For self-review prevention


@dataclass
class AssignmentResult:
    """Result for a single assignment."""

    item_id: str
    assignee_id: str


@dataclass
class DistributeResult:
    """Summary of a distribution run."""

    total_distributed: int = 0
    total_skipped: int = 0  # Already assigned
    total_unassignable: int = 0  # No eligible assignee (e.g. self-review)
    assignments: list[AssignmentResult] = field(default_factory=list)
    per_assignee: dict[str, int] = field(default_factory=dict)


async def get_assignee_names(
    db: AsyncSession, assignee_ids: list[str]
) -> dict[str, str]:
    """Look up display names for a list of user IDs."""
    if not assignee_ids:
        return {}
    result = await db.execute(
        select(User.id, User.display_name, User.email).where(
            User.id.in_(assignee_ids)
        )
    )
    return {r.id: r.display_name or r.email for r in result.all()}


def distribute_round_robin(
    items: list[DistributableItem],
    assignee_ids: list[str],
    existing_counts: dict[str, int] | None = None,
    prevent_self_review: bool = False,
    max_concurrent_per_user: int | None = None,
) -> DistributeResult:
    """Round-robin distribute items to assignees with min-count balancing.

    Pure function -- no DB access. Caller is responsible for creating the
    actual assignment records from the returned AssignmentResults.

    Args:
        items: Items to distribute (already filtered to exclude pre-assigned).
        assignee_ids: Pool of eligible assignee user IDs.
        existing_counts: Pre-loaded assignment counts per assignee for balancing.
            If None, starts from zero.
        prevent_self_review: If True, skip assignees whose ID matches item.operator_id.
        max_concurrent_per_user: If set, skip assignees who already have this many
            active assignments (based on existing_counts + newly assigned in this run).

    Returns:
        DistributeResult with assignments and summary counts.
    """
    if not assignee_ids:
        return DistributeResult(total_unassignable=len(items))

    counts: dict[str, int] = {aid: 0 for aid in assignee_ids}
    if existing_counts:
        for aid in assignee_ids:
            counts[aid] = existing_counts.get(aid, 0)

    result = DistributeResult()

    for item in items:
        # Build eligible list
        eligible = list(assignee_ids)

        if prevent_self_review and item.operator_id:
            eligible = [aid for aid in eligible if aid != item.operator_id]

        if max_concurrent_per_user is not None:
            eligible = [
                aid for aid in eligible if counts[aid] < max_concurrent_per_user
            ]

        if not eligible:
            result.total_unassignable += 1
            continue

        # Min-count balancing
        best = min(eligible, key=lambda aid: counts[aid])

        result.assignments.append(
            AssignmentResult(item_id=item.id, assignee_id=best)
        )
        counts[best] += 1
        result.per_assignee[best] = result.per_assignee.get(best, 0) + 1
        result.total_distributed += 1

    return result
