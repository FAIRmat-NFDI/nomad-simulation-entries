import json
import sys
from argparse import ArgumentParser, RawDescriptionHelpFormatter
from pathlib import Path
from textwrap import dedent
from time import sleep

import yaml

from nomad_simulation_test_pipeline.local import (
    EXAMPLE_CONFIG_FILE as EXAMPLE_CONFIG_FILE_LOCAL,
)
from nomad_simulation_test_pipeline.local import (
    PROGRAM_DESCRIPTION as PROGRAM_DESCRIPTION_LOCAL,
)
from nomad_simulation_test_pipeline.local import (
    run_pipeline_single,
)
from nomad_simulation_test_pipeline.oasis import (
    EXAMPLE_CONFIG_FILE as EXAMPLE_CONFIG_FILE_OASIS,
)
from nomad_simulation_test_pipeline.oasis import (
    NOMAD_URL,
    download_archive,
    reprocess_project,
    run_oasis_pipeline_single,
)
from nomad_simulation_test_pipeline.oasis import (
    PROGRAM_DESCRIPTION as PROGRAM_DESCRIPTION_OASIS,
)
from nomad_simulation_test_pipeline.utils import read_config_file, write_output_CSV


def main_local():
    parser = ArgumentParser(
        description=PROGRAM_DESCRIPTION_LOCAL,
        formatter_class=RawDescriptionHelpFormatter,
        epilog=dedent(f"Example config YAML:\n\n{EXAMPLE_CONFIG_FILE_LOCAL}"),
    )
    parser.add_argument("--entry-id",
                        default="none",
                        type=str, 
                        help="NOMAD entry_id of the entry to process")

    parser.add_argument("--local-mainfile",
                        default="none",
                        type=str, 
                        help="if data has been downloaded already, parse entry from this path instead")

    parser.add_argument("--nomad-exe-path",
                        default="nomad",
                        type=str,
                        help="path to NOMAD executable")

    parser.add_argument("--references-path",
                        default="data/references",
                        type=str,
                        help="relative local path to reference archives")
    
    parser.add_argument("--ignore-paths",
                        default=(),
                        nargs="+",
                        type=str, 
                        help="path in the schema to ignore when comparing to the reference")

    parser.add_argument("--config",
                        default="none",
                        type=str, 
                        help="path to config yaml file")

    parser.add_argument("--output-csv-path",
                        default="none",
                        type=str,
                        help="create a CSV with a table of the differences to the references at given path")

    parser.add_argument("--mainfile-only",
                        action="store_true",
                        help="only download the mainfile, ignore other files in the upload")

    parser.add_argument("--overwrite",
                        action="store_true",
                        help="overwrite existing files")

    parser.add_argument("--continue",
                        action="store_true",
                        help="continue with further entries even if parsing or processing failed for any number of entries",
                        dest="continue_")

    parser.add_argument("--skip-compare",
                        action="store_true",
                        help="skip comparison to the reference archive (located at data/references/ENTRY_ID.archive.json)")

    parser.add_argument("--assert",
                        action="store_true",
                        help="raise an exception if any differences are discovered",
                        dest="assert_")
    

    args = parser.parse_args()

    if args.config != "none":
        config = read_config_file(args.config)
    else:
        config = {}
    
    assert "entry-ids" in config or args.entry_id != "none", "Provide entry ids either as command line argument or in config file"

    if not "entry-ids" in config:
        entries = [args.entry_id]
        local_paths = [None] if args.local_mainfile == "none" else [args.local_mainfile]
    else:
        entries = config["entry-ids"]
        local_paths = list(config.get("local-mainfiles", []))
    if len(local_paths) < len(entries):
        local_paths += (len(entries) - len(local_paths)) * [None]

    results = {}
    for entry, local_path in zip(entries, local_paths):
        try:
            comparison_results, error_file_path = run_pipeline_single(
                entry,
                local_mainfile=local_path,
                mainfile_only = config.get("mainfile-only", args.mainfile_only),
                overwrite = config.get("overwrite", args.overwrite),
                nomad_exe_path = config.get("nomad-exe-path", args.nomad_exe_path),
                references_path = config.get("references-path", args.references_path),
                ignore_paths = config.get("ignore-paths", args.ignore_paths),
                skip_compare = config.get("skip-compare", args.skip_compare))
            results[entry] = {"comparison_results": comparison_results, "errors": error_file_path.read_text()}
        except Exception as e:
            if config.get("continue", args.continue_):
                print(f"Failed data preparation for entry {entry}, with exception {e!s}", file=sys.stderr)
            else:
                raise e  # noqa: TRY201
        sleep(1) # rate limit

    print(json.dumps(results))

    output_csv_path = config.get("output-csv-path", args.output_csv_path)

    if output_csv_path != "none":
        csv_path = Path(output_csv_path).absolute()
        if csv_path.exists() and not config.get("overwrite", args.overwrite):
            raise FileExistsError(f"File at {csv_path!s} exists! Set --overwrite flag to overwrite.")
        write_output_CSV(results, csv_path)

    if args.assert_:
        assert sum(len(result['comparison_results']) for result in results.values()) == 0, 'The comparison discovered differences between the candidate(s) and the reference'

def main_oasis():
    parser = ArgumentParser(
        description=PROGRAM_DESCRIPTION_OASIS,
        formatter_class=RawDescriptionHelpFormatter,
        epilog=dedent(f"Example config YAML:\n\n{EXAMPLE_CONFIG_FILE_OASIS}"),
    )
    parser.add_argument("--entry-ids",
                        default=[],
                        nargs="+",
                        help="entries to test")

    parser.add_argument("--project-ids",
                        default=[],
                        nargs="+",
                        help="projects to reprocess before testing")

    parser.add_argument("--reference-entry-id",
                        default="none",
                        type=str, 
                        help="NOMAD entry_id of the entry to create a reference")

    parser.add_argument("--references-path",
                        default="data/references",
                        type=str,
                        help="relative local path to reference archives")

    parser.add_argument("--processing-retries",
                        default=10,
                        type=int,
                        help="retries for checking if processing succeeded")

    parser.add_argument("--processing-sleeptime",
                        default=30,
                        type=int,
                        help="sleeptime in seconds between checks if processing succeeded")

    parser.add_argument("--ignore-paths",
                        default=(),
                        nargs="+",
                        type=str, 
                        help="path in the schema to ignore when comparing to the reference")

    parser.add_argument("--config",
                        default="none",
                        type=str, 
                        help="path to config yaml file")

    parser.add_argument("--output-csv-path",
                        default="none",
                        type=str,
                        help="create a CSV with a table of the differences to the references at given path")

    parser.add_argument("--nomad-url",
                        default=NOMAD_URL,
                        type=str,
                        help="URL of NOMAD instance to use")

    parser.add_argument("--overwrite",
                        action="store_true",
                        help="overwrite existing files")

    parser.add_argument("--continue",
                        action="store_true",
                        help="continue with further entries even if parsing or processing failed for any number of entries",
                        dest="continue_")

    parser.add_argument("--skip-compare",
                        action="store_true",
                        help="skip comparison to the reference archive (located at data/references/ENTRY_ID.archive.json)")

    parser.add_argument("--assert",
                        action="store_true",
                        help="raise an exception if any differences are discovered",
                        dest="assert_")
    
    parser.add_argument("--create-reference",
                        action="store_true",
                        help="create a reference archive at references-path")

    args = parser.parse_args()

    if args.config != "none":
        config = read_config_file(args.config)
    else:
        config = {}
    
    nomad_url = config.get("nomad-url", args.nomad_url)
    references_path = config.get("references-path", args.references_path)

    if args.create_reference:
        assert args.reference_entry_id != "none", "please provide entry id of reference to create with cli argument --reference-entry-id"
        archive = download_archive(args.reference_entry_id, nomad_url)
        processing_logs = archive.pop("processing_logs")
        out_path = Path(references_path).absolute() / f"{args.reference_entry_id}.archive.json"
        if out_path.exists() and not args.overwrite:
            raise FileExistsError(f"file exists at {out_path}")
        out_path.write_text(json.dumps(archive, indent=4))
        errors = [data for data in processing_logs if data["level"] in ['ERROR', 'EXCEPTION']]
        warnings = [data for data in processing_logs if data["level"] in ['WARNING']]
        if len(errors) > 0:
            print("==== created reference data had errors ====", file=sys.stderr)
            for error in errors:
                print(yaml.safe_dump(error), file=sys.stderr)
        if len(warnings) > 0:
            print("==== warning: created reference data had warnings ====", file=sys.stderr)
            for warning in warnings:
                print(yaml.safe_dump(warning), file=sys.stderr)
        return

    assert "entry-ids" in config or args.entry_ids != [], "Provide entry ids either as command line argument or in config file"

    if "project-ids" not in config and args.project_ids == []:
        print("warning: no reprocessing is done", file=sys.stderr)

    uploads = config.get("project-ids", args.project_ids)
    for upload_id in uploads:
        success = reprocess_project(upload_id, 
                                    nomad_url,
                                    retry=config.get("processing-retries", args.processing_retries),
                                    sleeptime=config.get("processing-sleeptime", args.processing_sleeptime))
        assert success, f"failed to process project {upload_id}"

    results = {}
    entries = config.get("entry-ids", args.entry_ids)
    for entry_id in entries:
        try:
            comparison_results, errors = run_oasis_pipeline_single(
                entry_id, 
                nomad_url,
                references_path = config.get("references-path", args.references_path),
                ignore_paths = config.get("ignore-paths", args.ignore_paths),
                skip_compare = config.get("skip-compare", args.skip_compare))
            results[entry_id] = {"comparison_results": comparison_results, "errors": errors}
        except Exception as e:
            if config.get("continue", args.continue_):
                print(f"Failed data preparation for entry {entry_id}, with exception {e!s}", file=sys.stderr)
            else:
                raise

    print(json.dumps(results, indent=4))

    output_csv_path = config.get("output-csv-path", args.output_csv_path)

    if output_csv_path != "none":
        csv_path = Path(output_csv_path).absolute()
        if csv_path.exists() and not config.get("overwrite", args.overwrite):
            raise FileExistsError(f"File at {csv_path!s} exists! Set --overwrite flag to overwrite.")
        write_output_CSV(results, csv_path)


    if args.assert_:
        assert sum(len(result['comparison_results']) for result in results.values()) == 0, 'The comparison discovered differences between the candidate(s) and the reference'
