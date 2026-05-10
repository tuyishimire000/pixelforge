"""Audit logging for config changes."""
from sqlalchemy.ext.asyncio import AsyncSession
from core.repository import ConfigChangeRepo


def _summarize_diff(old: dict | None, new: dict | None) -> str:
    """Generate a human-readable summary of what changed."""
    if old is None and new is not None:
        return "Config created"
    if old is not None and new is None:
        return "Config removed"
    if old is None and new is None:
        return "No change"

    changes = []
    all_keys = set((old or {}).keys()) | set((new or {}).keys())

    for key in sorted(all_keys):
        old_val = (old or {}).get(key)
        new_val = (new or {}).get(key)
        if old_val != new_val:
            if key == "cameras":
                old_count = len(old_val) if isinstance(old_val, list) else 0
                new_count = len(new_val) if isinstance(new_val, list) else 0
                if old_count != new_count:
                    changes.append(f"cameras: {old_count} \u2192 {new_count}")
                else:
                    changes.append("cameras: modified")
            else:
                changes.append(f"{key}: {old_val} \u2192 {new_val}")

    return "; ".join(changes) if changes else "No visible changes"


async def log_config_change(
    db: AsyncSession,
    entity_type: str,
    entity_id: str,
    previous_config: dict | None,
    new_config: dict | None,
    changed_by: str | None = None,
):
    """Log a config change if the config actually changed."""
    if previous_config == new_config:
        return None

    change = await ConfigChangeRepo.create(
        db,
        entity_type=entity_type,
        entity_id=entity_id,
        changed_by=changed_by,
        previous_config=previous_config,
        new_config=new_config,
        change_summary=_summarize_diff(previous_config, new_config),
    )
    return change
