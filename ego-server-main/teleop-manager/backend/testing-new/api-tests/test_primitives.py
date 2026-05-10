from core.ensemble.primitives import build_vocabulary_from_pairings


def test_build_vocabulary_adds_object_labels_and_groups() -> None:
    """Active primitives produce verb+object labels and their groups."""
    groups, labels = build_vocabulary_from_pairings(
        active_primitives=[
            {"verb": "grasp", "objects": ["towel"]},
            {"verb": "transport", "objects": ["towel"]},
        ],
        extra_primitives=[],
    )

    label_names = [entry["name"] for entry in labels]
    group_names = [entry["name"] for entry in groups]

    assert "Contact" in group_names
    assert "Movement" in group_names
    assert "grasp towel" in label_names
    assert "transport towel" in label_names


def test_build_vocabulary_bare_verb_when_no_objects() -> None:
    """Verbs without objects produce a bare verb label."""
    groups, labels = build_vocabulary_from_pairings(
        active_primitives=[{"verb": "idle", "objects": []}],
        extra_primitives=[],
    )

    label_names = [entry["name"] for entry in labels]
    assert "idle" in label_names


def test_build_vocabulary_extra_primitives_produce_labels() -> None:
    """Extra (task-specific) primitives produce labels."""
    groups, labels = build_vocabulary_from_pairings(
        active_primitives=[],
        extra_primitives=[
            {"verb": "fold", "objects": ["towel"], "group": "Manipulation", "description": "Fold object"},
        ],
    )

    label_names = [entry["name"] for entry in labels]
    group_names = [entry["name"] for entry in groups]

    assert "fold towel" in label_names
    assert "Manipulation" in group_names
