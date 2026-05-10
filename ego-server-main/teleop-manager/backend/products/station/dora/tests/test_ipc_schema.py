"""CI tests for IPC protocol schema drift and fixture integrity."""
import json
from pathlib import Path


from products.station.teleop_ipc.ipc_protocol import (
    ALL_MESSAGE_TYPES,
    generate_json_schema,
    parse_ipc_message,
)

_SCHEMA_PATH = Path(__file__).resolve().parent.parent.parent / "teleop_ipc" / "ipc_protocol.schema.json"
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "ipc_messages"


def test_schema_matches_golden():
    """Regenerated schema must match the committed golden file (structural comparison)."""
    assert _SCHEMA_PATH.exists(), (
        f"Golden schema not found at {_SCHEMA_PATH}. "
        "Run: python -m teleop_ipc.ipc_protocol --update"
    )
    current = generate_json_schema()
    golden = json.loads(_SCHEMA_PATH.read_text())
    assert current == golden, (
        "Schema drift detected! The Pydantic models have changed.\n"
        "Run: python -m teleop_ipc.ipc_protocol --update"
    )


def test_golden_fixtures_roundtrip():
    """Every fixture JSON must parse and round-trip to an identical dict."""
    fixture_files = sorted(_FIXTURES_DIR.glob("*.json"))
    assert len(fixture_files) > 0, f"No fixture files found in {_FIXTURES_DIR}"

    for fpath in fixture_files:
        original = json.loads(fpath.read_text())
        msg = parse_ipc_message(original)
        dumped = msg.model_dump(mode="json")
        assert dumped == original, (
            f"Round-trip mismatch for {fpath.name}:\n"
            f"  original: {original}\n"
            f"  dumped:   {dumped}"
        )


def test_all_message_types_have_fixtures():
    """Every type in ALL_MESSAGE_TYPES must appear in at least one fixture."""
    fixture_files = sorted(_FIXTURES_DIR.glob("*.json"))
    covered_types: set[str] = set()
    for fpath in fixture_files:
        data = json.loads(fpath.read_text())
        covered_types.add(data["type"])

    missing = ALL_MESSAGE_TYPES - covered_types
    assert not missing, f"Missing fixture files for message types: {missing}"
