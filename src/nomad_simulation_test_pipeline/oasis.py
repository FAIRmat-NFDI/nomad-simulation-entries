import json
import os
import sys
from pathlib import Path
from time import sleep

import requests

from nomad_simulation_test_pipeline.utils import compare_dicts

NOMAD_URL = "https://nomad-lab.eu/backend/playground/api/v1"
EXAMPLE_CONFIG_FILE = f"""continue: true
entry-ids:
- entry-id-1
- entry-id-2
project-ids:
- upload-id-1
nomad-url: {NOMAD_URL}
references-path: data/references
output-csv-path: oasis-differences.csv
ignore-paths:
- data.path1
- data.path2
processing-retries: 10
processing-sleeptime: 30
overwrite: false
skip-compare: false"""
PROGRAM_DESCRIPTION="""Reprocess uploads in the NOMAD playground and compare the archives to local references.

Authentication is done with a NOMAD PAT. To use it, please export NOMAD_PAT=<your_PAT> before running the program.

You can use a config file in yaml format to configure the program. 
If no config or arguments are used, default values apply. 
The config overrides command line arguments.
"""

class PATError(Exception):
    pass

def get_auth_headers():
    try:
        return {'Authorization': f'Bearer {os.environ["NOMAD_PAT"]}'}
    except KeyError:
        raise PATError("No NOMAD_PAT in env, please export variable NOMAD_PAT with the PAT used to access NOMAD.")

def query_for_processing(upload_id: str, 
                         nomad_url: str, 
                         retry=10, 
                         sleeptime=30) -> bool:
    url = f"{nomad_url}/uploads/{upload_id}"
    tries = 0
    success = False
    while tries < retry and not success:
        try:
            process = requests.get(url, headers=get_auth_headers())
            process.raise_for_status()
            assert process.json()["data"]["process_running"] == False, "Processing is still running"
            success = True
        except AssertionError:
            print(f"waiting for upload {upload_id}, attempt {tries+1} out of {retry}", file=sys.stderr)
            tries += 1
            sleep(sleeptime)
    return success

def download_archive(entry_id: str, nomad_url: str):
    url = f"{nomad_url}/entries/{entry_id}/archive"
    process = requests.get(url, headers=get_auth_headers())
    process.raise_for_status()
    return process.json()["data"]["archive"]

def reprocess_project(upload_id: str, 
                      nomad_url: str, 
                      retry: int=10, 
                      sleeptime: int=30):
    url = f"{nomad_url}/uploads/{upload_id}/action/process"
    process = requests.post(url, headers=get_auth_headers())
    process.raise_for_status()
    success = query_for_processing(upload_id, nomad_url, retry=retry, sleeptime=sleeptime)
    return success

def run_oasis_pipeline_single(entry_id, 
                              nomad_url: str,
                              ignore_paths: list | None = None, 
                              references_path: str | Path = "data/references",
                              skip_compare: bool = False):
    archive = download_archive(entry_id, nomad_url)
    processing_logs = archive.pop("processing_logs")
    errors = [data for data in processing_logs if data["level"] in ['ERROR', 'EXCEPTION']]
    if not skip_compare:
        ref_path = Path(references_path).absolute() / f"{entry_id}.archive.json"
        reference_archive = json.loads(ref_path.read_text())
        comparison_results = compare_dicts(archive, reference_archive, ignore_paths=ignore_paths)
    else:
        comparison_results = []
    return [comparison_results, errors]
