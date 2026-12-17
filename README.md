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
- `entries/by_code/LAMMPS_README.md`: Guide to the LAMMPS catalog, query scopes, and representative lists
- `entries/by_code/<CODE>_run_metadata.json`: Per-code collection metadata (timestamp, query parameters, statistics)
- `data/code_overview.csv`: Total entries, authors, and datasets per simulation code
- `data/code_author_overview.csv`: Entry counts per code/author
- `data/code_author_dataset_overview.csv`: Entry counts per code/author/dataset
- `data/global_author_dataset_overview.csv`: Entry counts per author/dataset across all codes
- `data/run_metadata.json`: Global run metadata (timestamp, args, base URL, and call counts)
- `data/query_index.json`: Index of NOMAD API queries with full POST bodies for reproducibility

## Query Index

`data/query_index.json` maps reference files to the NOMAD API queries that produced them. It documents:

- Full NOMAD POST query bodies for reproducibility
- URL equivalents for browser testing, where available
- Total entries found and selection criteria
- Query-specific notes (e.g., program name spelling)

Some manually curated JSONL rows also carry `query_ids` and `method_name` fields. Catalog
selection rows instead record `picked_by`, `selection_group`, and `bucket_entry_count`;
their sidecar metadata files record the seed and selection settings.

## Query Options

### Parser catalog and representative selection

The parser-based catalog includes entries without normalized results, including processing
failures. The selector can pick one deterministic representative per metadata group. See
[the LAMMPS guide](entries/by_code/LAMMPS_README.md) for the current catalog, query scopes,
sample lists, limitations, and commands.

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
output-csv-path: local-differences.csv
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
- `output-csv-path` sets the path to an optional CSV report of archive differences.
- `ignore-paths`: Archive paths to exclude from comparison.
- `nomad-exe-path`: Path to the local NOMAD executable.
- `mainfile-only`: Download only the mainfile instead of all associated raw files.
- `overwrite` allows replacing existing downloaded files and CSV reports.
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

Use `--output-csv-path` to also write one CSV row per archive difference, including the entry ID, archive path, and difference kind.

```bash
nomad-simulation-test-pipeline --entry-id ENTRY_ID --output-csv-path local-differences.csv
```

Use `--overwrite` or set `overwrite: true` in the YAML config to replace an existing report.

# NOMAD Oasis Parser Test Pipeline

This pipeline reprocesses uploads on a NOMAD Oasis instance and compares the resulting entry archives against local reference archives. It uses the NOMAD playground by default.

## Usage

Export a personal access token (PAT) for the NOMAD instance before running the pipeline.

```bash
export NOMAD_PAT='YOUR_NOMAD_PAT'
```

Compare existing entry archives against their references.

```bash
nomad-simulation-oasis-pipeline --entry-ids ENTRY_ID_1 ENTRY_ID_2
```

Reprocess an upload before comparing its entries. Pass upload IDs to `--project-ids` and entry IDs to `--entry-ids`.

```bash
nomad-simulation-oasis-pipeline --project-ids UPLOAD_ID --entry-ids ENTRY_ID_1 ENTRY_ID_2
```

Alternatively, use a YAML configuration file.

```bash
nomad-simulation-oasis-pipeline --config oasis.yaml
```

Example configuration

```yaml
entry-ids:
  - ENTRY_ID_1
  - ENTRY_ID_2
project-ids:
  - UPLOAD_ID
nomad-url: https://nomad-lab.eu/backend/playground/api/v1
references-path: data/references
output-csv-path: oasis-differences.csv
ignore-paths:
  - data.path1
  - data.path2
processing-retries: 10
processing-sleeptime: 30
overwrite: false
continue: true
skip-compare: false
```

### Configuration options

- `entry-ids` lists the NOMAD entries to check.
- `project-ids` lists the upload IDs to reprocess before checking entries. Omit it to use the existing archives.
- `nomad-url` sets the API base URL of the NOMAD instance.
- `references-path` sets the local reference archive directory, which defaults to `data/references`. Relative paths are resolved from the current working directory.
- `output-csv-path` sets the path to an optional CSV report of archive differences.
- `ignore-paths` lists archive paths to exclude from comparison.
- `processing-retries` sets the maximum number of status checks per upload, which defaults to 10.
- `processing-sleeptime` sets the wait in seconds when an upload is still processing, which defaults to 30.
- `overwrite` allows replacing an existing CSV report and existing reference archives
- `continue` lets the pipeline check subsequent entries after a download or comparison fails. A reprocessing failure stops the run before entries are checked.
- `skip-compare` skips reference comparison and still reports processing errors from the downloaded archives.

Configuration file values take precedence over their corresponding command-line arguments. Use `--help` for all available command-line options.

### Create a reference archive

Save the current archive before reprocessing an entry. Create the reference directory first if it does not exist.

```bash
mkdir -p data/references
nomad-simulation-oasis-pipeline --create-reference --reference-entry-id ENTRY_ID
```

The command writes `data/references/ENTRY_ID.archive.json` without the processing logs. It prints processing errors and warnings to standard error. Use `--references-path` to choose another directory and `--overwrite` to replace an existing reference.

### Fail on archive differences

Use `--assert` to exit with a nonzero status if any comparison reports differences. The pipeline prints the JSON results first.

```bash
nomad-simulation-oasis-pipeline --config oasis.yaml --assert
```

### Output

The pipeline prints a JSON object keyed by entry ID. Each entry contains archive differences under `comparison_results` and processing log records at level `ERROR` or `EXCEPTION` under `errors`. With `--continue`, failed entries are omitted from the JSON and their failures are printed to standard error.

Use `--output-csv-path` to also write one CSV row per archive difference, including the entry ID, archive path, and difference kind.

```bash
nomad-simulation-oasis-pipeline --entry-ids ENTRY_ID --output-csv-path oasis-differences.csv
```

Use `--overwrite` or set `overwrite: true` in the YAML config to replace an existing report.
