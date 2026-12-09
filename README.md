# nomad-simulation-entries

Curates a small, representative set of public NOMAD simulation entry IDs for testing. The tool queries the public NOMAD `/entries/query` API and uses metadata-only requests (no archive downloads).

## Quickstart

```bash
# ORCA-only scan, minimal fields (one representative per author)
uv run python -m scripts.collect_entries --outdir . --seed 0 --page-size 200 --codes ORCA --include-fields entry_id main_author --verbose

# h5md parser entries (collect all entries, including upload_id)
uv run python -m scripts.collect_entries --outdir . --seed 0 --page-size 200 --codes "atomisticparsers:h5md_parser_entry_point" --query-by parser_name --include-fields entry_id main_author --include-upload-id --collect-all --verbose
```

Outputs land in `data/` and `entries/by_code/`. Reruns with the same `--seed` are deterministic.

## What gets produced

- `entries/by_code/<CODE>.jsonl`: Entry IDs with metadata (one per author by default, or all entries with `--collect-all`)
- `entries/by_code/<CODE>_run_metadata.json`: Per-code collection metadata (timestamp, query parameters, statistics)
- `data/code_overview.csv`: Total entries, authors, and datasets per simulation code
- `data/code_author_overview.csv`: Entry counts per code/author
- `data/code_author_dataset_overview.csv`: Entry counts per code/author/dataset
- `data/global_author_dataset_overview.csv`: Entry counts per author/dataset across all codes
- `data/run_metadata.json`: Global run metadata (timestamp, args, base URL, and call counts)
- `data/query_index.json`: Index of NOMAD API queries with full POST bodies for reproducibility

## Query Index

Entries selected via `data/query_index.json` include a `query_ids` field linking to specific NOMAD API queries. The query index documents:

- Full NOMAD POST query bodies for reproducibility
- URL equivalents for browser testing
- Total entries found and selection criteria
- Query-specific notes (e.g., program name spelling)

Each entry in JSONL files includes:
- `query_ids`: List of query IDs (ordered by execution) from `query_index.json`
- `method_name`: List of methods (e.g., `["DFT"]`, `["GW"]`) ordered by execution
- `picked_by`: Source of entry selection (`"scan"` for automated, `"data/query_index.json"` for manual curation)

## Query Options

### Query by simulation code (default)

By default, the tool queries entries by `results.method.simulation.program_name`:

```bash
uv run python -m scripts.collect_entries --codes GROMACS LAMMPS --outdir . --seed 0 --page-size 200
```

Entries are stored with a `code` field indicating the simulation program.

### Query by parser entry point

To query by `parser_name` (e.g., for parsers like h5md), use `--query-by parser_name`:

```bash
uv run python -m scripts.collect_entries --codes "atomisticparsers:h5md_parser_entry_point" --query-by parser_name --outdir . --seed 0 --page-size 200
```

Entries are stored with an `entry_point` field indicating the parser entry point.

### Collect all entries vs. representatives

**Default behavior**: Selects one representative entry per (code, main_author) bucket using deterministic hashing.

```bash
# Get one representative per author for ORCA
uv run python -m scripts.collect_entries --codes ORCA --outdir .
```

**Collect all entries**: Use `--collect-all` to store every entry instead of just representatives.

```bash
# Get all h5md entries (useful for smaller datasets)
uv run python -m scripts.collect_entries --codes "atomisticparsers:h5md_parser_entry_point" --query-by parser_name --collect-all --outdir .
```

## Command-line options

- `--codes`: Simulation codes or parser entry points to process (required, space-separated)
- `--query-by`: Query by `program_name` (default) or `parser_name`
- `--collect-all`: Collect all entries instead of one representative per author
- `--outdir`: Output directory (default: current directory)
- `--seed`: Random seed for deterministic selection (default: 0)
- `--page-size`: Entries per API page (default: 500)
- `--max-authors-per-code`: Maximum authors per code (default: 25)
- `--include-fields`: Metadata fields to request (default: entry_id, main_author, datasets)
- `--include-upload-id`: Also fetch/store `upload_id` in JSONL rows
- `--author-quantity`: NOMAD quantity for author (default: main_author)
- `--base-url`: NOMAD API base URL (default: https://nomad-lab.eu/prod/v1/api/v1)
- `--verbose`: Enable debug logging

## Notes

- Always queries with `owner=public`
- Selection is deterministic (seeded hashing of entry IDs) and deduplicated per code
- You can limit processing to specific codes to iterate quickly
- Each code/parser gets its own metadata file saved alongside the entries JSONL
- Simulation code queries use `results.method.simulation.program_name`
- Parser queries use `parser_name`

# nomad_simulation_test_pipeline

# Local NOMAD Parser Test Pipeline

This script tests local NOMAD parser implementations using data from the public NOMAD repository or previously downloaded local files. It runs the local NOMAD parser and compares the resulting archives against reference archives.

## Usage

Download and process a NOMAD entry:

```bash
nomad-simulation-test-pipeline --entry-id ENTRY_ID
```

Process an existing local mainfile without downloading data:

```bash
nomad-simulation-test-pipeline --entry-id ENTRY_ID --local-mainfile simulation.out
```

Use `--references-path` to choose a directory of reference archives.

```bash
nomad-simulation-test-pipeline --entry-id ENTRY_ID --references-path path/to/references
```

Alternatively, use a YAML configuration file to process multiple entries:

```bash
nomad-simulation-test-pipeline --config config.yaml
```

Example configuration:

```yaml
entry-ids:
  - ENTRY_ID_1
  - ENTRY_ID_2
  - ENTRY_ID_3
local-mainfiles:
  - simulation.out
  - null
references-path: path/to/references
ignore-paths:
  - data.path1
  - data.path2
nomad-exe-path: nomad
mainfile-only: false
overwrite: false
continue: true
skip-compare: false
```

### Configuration options

- `entry-ids`: NOMAD entry IDs to process.
- `local-mainfiles`: Local mainfile paths corresponding to the entry IDs in the same order. Use `null` or omit trailing paths to download the corresponding entries instead.
- `references-path` sets the reference archive directory, which defaults to `data/references`. Relative paths are resolved from the current working directory. Absolute paths are also supported.
- `ignore-paths`: Archive paths to exclude from comparison.
- `nomad-exe-path`: Path to the local NOMAD executable.
- `mainfile-only`: Download only the mainfile instead of all associated raw files.
- `overwrite`: Allow overwriting existing downloaded files.
- `continue`: Continue processing subsequent entries if an entry fails.
- `skip-compare`: Skip comparison against reference archives.

Configuration file values take precedence over their corresponding command-line arguments. Use `--help` for all available command-line options.

### Fail on archive differences

Pass the `--assert` command-line flag to make the pipeline exit with a nonzero status if any comparison reports differences. The pipeline prints the JSON results before raising the assertion.

```bash
nomad-simulation-test-pipeline --config config.yaml --assert
```

The assertion checks only differences reported by comparisons. It honors `--ignore-paths` and has no differences to check when comparison is skipped. Entries omitted under `--continue` are outside the assertion's scope.

### Output

Downloaded files, generated archives and parser logs are stored in `data/<ENTRY_ID>/`. When comparison is enabled, provide `<ENTRY_ID>.archive.json` in the reference archive directory.

Comparison results and parser logs are printed to standard output in JSON format. Failed entries are omitted from the results when `--continue` is enabled. A one-second delay is applied after each processed or skipped entry.
