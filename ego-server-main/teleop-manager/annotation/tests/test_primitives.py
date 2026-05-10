from __future__ import annotations

from annotator.primitives import build_vocabulary_from_pairings, normalize_object_name


def test_build_vocabulary_from_pairings() -> None:
    groups, labels = build_vocabulary_from_pairings(
        active_primitives=[
            {"verb": "grasp", "objects": ["cup"]},
            {"verb": "idle", "objects": []},
        ],
        extra_primitives=[
            {
                "verb": "twirl",
                "objects": ["cup"],
                "group": "Manipulation",
                "description": "Rotate cup in-hand",
            }
        ],
    )

    group_names = {g["name"] for g in groups}
    label_names = {l["name"] for l in labels}

    assert "Contact" in group_names
    assert "State" in group_names
    assert "Manipulation" in group_names
    assert "grasp cup" in label_names
    assert "idle" in label_names
    assert "twirl cup" in label_names
    assert all(str(label.get("color") or "").startswith("#") for label in labels)


def test_underscores_normalized_to_spaces() -> None:
    """Object names with underscores should become spaces in labels."""
    _, labels = build_vocabulary_from_pairings(
        active_primitives=[
            {"verb": "approach", "objects": ["tape_dispenser", "cardboard_box_edge"]},
            {"verb": "grasp", "objects": ["tape_roll"]},
        ],
        extra_primitives=[
            {
                "verb": "tear",
                "objects": ["paper_towel_sheet"],
                "group": "Manipulation",
                "description": "Tear off a sheet",
            }
        ],
    )

    label_names = {l["name"] for l in labels}
    assert "approach tape dispenser" in label_names
    assert "approach cardboard box edge" in label_names
    assert "grasp tape roll" in label_names
    assert "tear paper towel sheet" in label_names
    # No underscores in any label name
    for label in labels:
        assert "_" not in label["name"], f"underscore in label: {label['name']}"


def test_normalize_object_name() -> None:
    assert normalize_object_name("tape_dispenser") == "tape dispenser"
    assert normalize_object_name("cardboard_box_edge") == "cardboard box edge"
    assert normalize_object_name("table") == "table"
    assert normalize_object_name("") == ""
