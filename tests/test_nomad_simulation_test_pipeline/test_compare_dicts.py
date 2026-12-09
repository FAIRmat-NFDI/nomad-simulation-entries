# thanks chatty
from copy import deepcopy

import pytest

from nomad_simulation_test_pipeline.utils import compare_dicts


@pytest.fixture
def archive():
    return {
        "run": [
            {
                "raw_id": "abc",
                "calculation": [
                    {
                        "energy": {
                            "total": {"value": -2.5e-14},
                        },
                        "forces": [[1.0, 2.0, 3.0]],
                    }
                ],
            },
            {
                "raw_id": "def",
            },
        ],
        "metadata": {
            "entry_name": "original",
        },
    }


def test_equal(archive):
    assert compare_dicts(archive, deepcopy(archive)) == []


def test_nested_difference(archive):
    other = deepcopy(archive)

    other["run"][0]["calculation"][0]["energy"]["total"]["value"] = -2.6e-14
    other["run"][0]["calculation"][0]["forces"][0][1] = 4.0

    assert compare_dicts(archive, other) == [
        {
            "path": "run.0.calculation.0.energy.total.value",
            "kind": "different",
            "candidate": -2.5e-14,
            "reference": -2.6e-14,
        },
        {
            "path": "run.0.calculation.0.forces.0.1",
            "kind": "different",
            "candidate": 2.0,
            "reference": 4.0,
        },
    ]


@pytest.mark.parametrize(
    "ignore_paths, expected_paths",
    [
        (
            [],
            ["run.0.raw_id", "run.1.raw_id", "metadata.entry_name"],
        ),
        (
            ["run.raw_id"],
            ["metadata.entry_name"],
        ),
        (
            ["run.0.raw_id"],
            ["run.1.raw_id", "metadata.entry_name"],
        ),
        (
            ["run.0"],
            ["run.1.raw_id", "metadata.entry_name"],
        ),
        (
            ["run.raw_id", "metadata"],
            [],
        ),
    ],
)
def test_ignore_paths(archive, ignore_paths, expected_paths):
    other = deepcopy(archive)

    other["run"][0]["raw_id"] = "xyz"
    other["run"][1]["raw_id"] = "uvw"
    other["metadata"]["entry_name"] = "changed"

    differences = compare_dicts(
        archive,
        other,
        ignore_paths=ignore_paths,
    )

    assert [diff["path"] for diff in differences] == expected_paths


def test_missing_keys_and_list_elements():
    candidate = {"removed": None, "items": [1, 2]}
    reference = {"added": 3, "items": [1]}

    assert compare_dicts(candidate, reference) == [
        {
            "path": "removed",
            "kind": "missing_reference",
            "candidate": None,
        },
        {
            "path": "items.1",
            "kind": "missing_reference",
            "candidate": 2,
        },
        {
            "path": "added",
            "kind": "missing_candidate",
            "reference": 3,
        },
    ]

    assert compare_dicts(
        candidate,
        reference,
        ignore_paths=["removed", "items.1", "added"],
    ) == []


@pytest.mark.parametrize(
    "left, right, options, equal",
    [
        (1e-26, 2e-26, {}, False),
        (1.0, 1.0000001, {"rel_tol": 1e-6}, True),
        (0.0, 1e-26, {"abs_tol": 1e-25}, True),
        (1, 1.0, {}, False),
        (True, 1, {}, False),
    ],
)
def test_leaf_comparison(left, right, options, equal):
    differences = compare_dicts(
        {"value": left},
        {"value": right},
        **options,
    )

    assert (not differences) == equal
