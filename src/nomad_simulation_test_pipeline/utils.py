from collections import deque
from itertools import chain
from math import isclose
from pathlib import Path

import yaml
from pandas import DataFrame


def read_config_file(config_path: str):
    config_path = Path(config_path)
    return yaml.safe_load(config_path.read_text())


def write_output_CSV(differences: dict, output_path: Path | str):
    data = DataFrame([
        {"entry_id": entry_id, **result}
        for entry_id, entry in differences.items()
        for result in entry["comparison_results"]
    ])
    data.to_csv(output_path, index=False)


# thanks chatty
def compare_dicts(
    candidate,
    reference,
    ignore_paths=(),
    *,
    rel_tol=0.0,
    abs_tol=0.0,
):
    ignored = set(ignore_paths)
    missing = object()

    def compare(a, b, path=()):
        current_path = ".".join(map(str, path))
        schema_path = ".".join(
            p for p in path if isinstance(p, str)
        )

        if current_path in ignored or schema_path in ignored:
            return

        if a is missing:
            yield {
                "path": current_path,
                "kind": "missing_candidate",
                "reference": b,
            }

        elif b is missing:
            yield {
                "path": current_path,
                "kind": "missing_reference",
                "candidate": a,
            }

        elif isinstance(a, dict) and isinstance(b, dict):
            for key in dict.fromkeys((*a, *b)):
                yield from compare(
                    a.get(key, missing),
                    b.get(key, missing),
                    path + (key,),
                )

        elif isinstance(a, list) and isinstance(b, list):
            yield from compare_lists(a, b, path)

        else:
            if isinstance(a, float) and isinstance(b, float):
                equal = isclose(
                    a, b,
                    rel_tol=rel_tol,
                    abs_tol=abs_tol,
                )
            else:
                equal = type(a) is type(b) and a == b

            if not equal:
                yield {
                    "path": current_path,
                    "kind": "different",
                    "candidate": a,
                    "reference": b,
                }

    def compare_lists(a, b, path):
        """Compare lists without considering their ordering."""
        size = max(len(a), len(b))

        candidate_match = {}
        reference_match = {}

        def candidate(i, j):
            """Construct arguments for comparing two elements."""
            return (
                a[i] if i < len(a) else missing,
                b[j] if j < len(b) else missing,
                path + (i if i < len(a) else j,),
            )

        def augment(start):
            """Find a match, rearranging existing matches if needed."""
            queue = deque([start])
            parents = {}

            while queue:
                i = queue.popleft()

                # Prefer the original index, then try other indices.
                for j in chain(range(i, size), range(i)):
                    if j in parents:
                        continue

                    # A candidate matches if it produces no differences.
                    if next(compare(*candidate(i, j)), None) is not None:
                        continue

                    parents[j] = i

                    if j not in reference_match:
                        # Found an available match. Update assignments.
                        while j is not None:
                            i = parents[j]
                            previous = candidate_match.get(i)

                            candidate_match[i] = j
                            reference_match[j] = i

                            j = previous

                        return

                    queue.append(reference_match[j])

        # Find as many equivalent pairs as possible.
        for i in range(size):
            augment(i)

        # Report differences between remaining unmatched elements.
        unmatched_candidate = (
            i for i in range(size) if i not in candidate_match
        )
        unmatched_reference = (
            j for j in range(size) if j not in reference_match
        )

        for i, j in zip(unmatched_candidate, unmatched_reference):
            yield from compare(*candidate(i, j))

    return list(compare(candidate, reference))
