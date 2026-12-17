import json
import os
import sys
import zipfile
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from subprocess import CalledProcessError, run

import requests

from nomad_simulation_test_pipeline.utils import compare_dicts

QUERY_URL="https://nomad-lab.eu/backend/api/v1/entries/query"
RAW_FILES_URL="https://nomad-lab.eu/backend/api/v1/entries/ENTRY_ID/raw"
RAW_MAINFILE_URL="https://nomad-lab.eu/backend/api/v1/entries/ENTRY_ID/raw/MAINFILE_NAME"
BASE_QUERY = {
  "owner": "visible",
  "query": {
    "entry_id:any": [
      "ENTRY_ID"
    ]
  },
  "pagination": {
    "order_by": "upload_create_time",
    "order": "desc",
    "page_size": 1
  },
  "required": {
    "include": [
      "entry_id",
      "mainfile"
    ]
  }
}
EXAMPLE_CONFIG_FILE="""continue: true
entry-ids:
- a
- b
- c
local-mainfiles:
- path/to/a
- path/to/b
- path/to/c
references-path: data/references
output-csv-path: local-differences.csv
ignore-paths:
- data.path1
- data.path2
mainfile-only: false
nomad-exe-path: nomad
overwrite: false
skip-compare: false"""
PROGRAM_DESCRIPTION="""Run local NOMAD parser test pipeline with data hosted on the public NOMAD repository.

You can use a config file in yaml format to configure the program. 
If no config or arguments are used, default values apply.
The config overrides command line arguments."""

def get_mainfile_content(entry_id: str) -> tuple[str, str]:
    query = deepcopy(BASE_QUERY)
    query["query"]["entry_id:any"] = [entry_id]
    result = requests.post(QUERY_URL, json=query)
    result.raise_for_status()
    mainfile_name = result.json()["data"][0]["mainfile"].split("/")[-1]
    resp = requests.get(RAW_MAINFILE_URL.replace("ENTRY_ID", entry_id).replace("MAINFILE_NAME", mainfile_name))
    resp.raise_for_status()
    return (mainfile_name, resp.text)

def get_raw_files(entry_id: str) -> zipfile.ZipFile:
    entry_raw_request = requests.get(RAW_FILES_URL.replace("ENTRY_ID", entry_id))
    entry_raw_request.raise_for_status()
    return zipfile.ZipFile(BytesIO(entry_raw_request.content))

def prepare_out_path(entry_id: str, root: str = "data"):
    out_path = (Path(root) / entry_id).absolute()
    os.makedirs(out_path, exist_ok=True)
    return out_path

def write_mainfile(entry_id: str, mainfile_name: str, mainfile_content: str, overwrite: bool = False) -> Path:
    out_path = prepare_out_path(entry_id)
    out_file_path = out_path / mainfile_name
    if not os.path.exists(out_file_path) or overwrite:
        out_file_path.write_text(mainfile_content)
    else:
        raise FileExistsError(f'File at {out_file_path!s} exists.')
    return out_file_path

def write_raw_files(entry_id: str, zipped_raw_data: zipfile.ZipFile, overwrite: bool = False) -> Path:
    out_path = prepare_out_path(entry_id)
    if len(os.listdir(out_path)) == 0 or overwrite:
        zipped_raw_data.extractall(out_path)
    else:
        raise FileExistsError(f'Directory at {out_path!s} is not empty ({os.listdir(out_path)}). Can only extract to empty directory.')
    with open(out_path/"manifest.json", "r") as f_:
        out_file_path = out_path / json.load(f_)[0]["mainfile"]
    return out_file_path

def run_parser(nomad_exe_path: str, out_file_path: str | Path, entry_id: str) -> tuple[Path]:
    out_path = prepare_out_path(entry_id)
    process = run([nomad_exe_path, "parse", str(out_file_path), "--show-archive"], capture_output=True)  # noqa: PLW1510
    try:
        process.check_returncode()
    except CalledProcessError:
        print(process.stderr, file=sys.stderr)
        raise
    archive_file_path = out_path / f"{entry_id}.archive.json"
    archive_file_path.write_text(process.stdout.decode())
    error_file_path = out_path / f"{entry_id}.archive.err"
    error_file_path.write_text(process.stderr.decode())
    return (archive_file_path, error_file_path)

def compare_to_reference(entry_id: str, 
                         archive_file_path: Path, 
                         ignore_paths: list | None = None, 
                         references_path: str | Path = 'data/references') -> list[dict]:
    ignore_paths = [] if ignore_paths is None else ignore_paths
    ref_path = Path(references_path).absolute() / f"{entry_id}.archive.json"
    reference_archive = json.loads(ref_path.read_text())
    parsed_archive = json.loads(archive_file_path.read_text())    
    return compare_dicts(parsed_archive, reference_archive, ignore_paths=ignore_paths)

def prepare_files(entry_id: str, mainfile_only: bool = False, overwrite: bool = False):
    if mainfile_only:
        out_file_path = write_mainfile(entry_id, *get_mainfile_content(entry_id), overwrite=overwrite)
    else:
        out_file_path = write_raw_files(entry_id, get_raw_files(entry_id), overwrite=overwrite)
    return out_file_path

def run_pipeline_single(entry_id: str, 
                        mainfile_only: bool = False, 
                        overwrite: bool = False, 
                        nomad_exe_path: str = "nomad",
                        references_path: str | Path = "data/references", 
                        local_mainfile: str | None = None,
                        ignore_paths: list | None = None, 
                        skip_compare: bool = False) -> list[list, Path]:
    if local_mainfile is None:
        out_file_path = prepare_files(entry_id, mainfile_only=mainfile_only, overwrite=overwrite)
    else:
        out_file_path = local_mainfile
    archive_file_path, error_file_path = run_parser(nomad_exe_path, out_file_path, entry_id)
    if not skip_compare:
        comparsion_results = compare_to_reference(entry_id, 
                                                  archive_file_path, 
                                                  ignore_paths=ignore_paths, 
                                                  references_path=references_path)
    else:
        comparsion_results = []
    return [comparsion_results, error_file_path]
