import json
import sys
import zipfile
from csv import DictReader
from io import BytesIO
from subprocess import CalledProcessError, CompletedProcess
from unittest.mock import Mock, call

import pytest
import requests
import yaml
from nomad_simulation_test_pipeline import cli
from nomad_simulation_test_pipeline import local as pipeline

ENTRY_ID = "test-entry"
SECOND_ENTRY_ID = "second-entry"
FAILED_ENTRY_ID = "failed-entry"
LOCAL_ENTRY_ID = "local-entry"
SECOND_LOCAL_ENTRY_ID = "second-local-entry"
MAINFILE = "simulation.out"
MAINFILE_CONTENT = "Example simulation output"
ARCHIVE = {"data": {"energy": 1.0}}

BASE_URL = "https://nomad-lab.eu/backend/api/v1/entries"
RAW_URL = f"{BASE_URL}/{ENTRY_ID}/raw"
MAINFILE_URL = f"{RAW_URL}/{MAINFILE}"


@pytest.fixture(autouse=True)
def working_directory(tmp_path, monkeypatch):
    """Run each test in an isolated temporary directory."""
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def mock_sleep(monkeypatch):
    """Prevent real rate-limit delays."""
    sleep = Mock()
    monkeypatch.setattr(cli, "sleep", sleep)
    return sleep


@pytest.fixture(autouse=True)
def mock_downloads(monkeypatch):
    """Mock all NOMAD API requests using an in-memory ZIP archive."""
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(MAINFILE, MAINFILE_CONTENT)
        archive.writestr("auxiliary.txt", "Additional simulation data")
        archive.writestr(
            "manifest.json", json.dumps([{"mainfile": MAINFILE}])
        )

    def metadata_response(url, *, json):
        assert url == f"{BASE_URL}/query"
        entry_id = json["query"]["entry_id:any"][0]
        if entry_id not in (ENTRY_ID, SECOND_ENTRY_ID):
            raise AssertionError(f"Unexpected metadata query: {entry_id}")
        response = Mock()
        response.json.return_value = {
            "data": [{"entry_id": entry_id, "mainfile": MAINFILE}]
        }
        return response

    post = Mock(side_effect=metadata_response)
    failed_response = Mock()
    failed_response.raise_for_status.side_effect = requests.HTTPError(
        "Download failed"
    )

    responses = {f"{BASE_URL}/{FAILED_ENTRY_ID}/raw": failed_response}
    for entry_id in (ENTRY_ID, SECOND_ENTRY_ID):
        raw_url = f"{BASE_URL}/{entry_id}/raw"
        responses[raw_url] = Mock(content=buffer.getvalue())
        responses[f"{raw_url}/{MAINFILE}"] = Mock(text=MAINFILE_CONTENT)

    get = Mock(side_effect=lambda url: responses[url])
    monkeypatch.setattr(pipeline.requests, "post", post)
    monkeypatch.setattr(pipeline.requests, "get", get)
    return get, post


@pytest.fixture
def mock_parser(monkeypatch):
    """Mock execution of the local NOMAD parser."""
    process = CompletedProcess(
        args=[],
        returncode=0,
        stdout=json.dumps(ARCHIVE).encode(),
        stderr=b"Example parser log",
    )
    mock_run = Mock(return_value=process)
    monkeypatch.setattr(pipeline, "run", mock_run)
    return mock_run


@pytest.fixture
def make_local_mainfile(tmp_path):
    """Create a pre-existing mainfile for an entry."""
    def create(entry_id, relative_path=MAINFILE):
        path = tmp_path / "data" / entry_id / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(MAINFILE_CONTENT)
        return path

    return create


@pytest.fixture
def write_config(tmp_path, monkeypatch):
    """Write a YAML config and configure the CLI to read it."""
    def write(config):
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(config))
        monkeypatch.setattr(sys, "argv", ["pipeline", "--config", str(path)])
        return path

    return write


def expected_parser_call(path, executable="nomad"):
    return call(
        [executable, "parse", str(path), "--show-archive"],
        capture_output=True,
    )


@pytest.mark.parametrize("mainfile_only", [False, True])
def test_prepare_files(tmp_path, mock_downloads, mainfile_only):
    get, post = mock_downloads
    mainfile_path = pipeline.prepare_files(
        ENTRY_ID, mainfile_only=mainfile_only
    )
    entry_dir = tmp_path / "data" / ENTRY_ID

    assert mainfile_path == entry_dir / MAINFILE
    assert mainfile_path.read_text() == MAINFILE_CONTENT

    if mainfile_only:
        get.assert_called_once_with(MAINFILE_URL)
        post.assert_called_once()
        assert post.call_args.kwargs["json"]["query"] == {
            "entry_id:any": [ENTRY_ID]
        }
        assert not (entry_dir / "auxiliary.txt").exists()
        assert not (entry_dir / "manifest.json").exists()
    else:
        get.assert_called_once_with(RAW_URL)
        post.assert_not_called()
        assert (entry_dir / "auxiliary.txt").exists()
        assert (entry_dir / "manifest.json").exists()


@pytest.mark.parametrize("mainfile_only", [False, True])
def test_overwrite(mainfile_only):
    mainfile_path = pipeline.prepare_files(
        ENTRY_ID, mainfile_only=mainfile_only
    )
    mainfile_path.write_text("Old content")

    with pytest.raises(FileExistsError):
        pipeline.prepare_files(
            ENTRY_ID, mainfile_only=mainfile_only, overwrite=False
        )

    pipeline.prepare_files(
        ENTRY_ID, mainfile_only=mainfile_only, overwrite=True
    )
    assert mainfile_path.read_text() == MAINFILE_CONTENT


def test_prepare_out_path(tmp_path):
    path = pipeline.prepare_out_path(ENTRY_ID, root="other-data")
    assert path == tmp_path / "other-data" / ENTRY_ID
    assert path.is_dir()
    assert pipeline.prepare_out_path(ENTRY_ID, root="other-data") == path


def test_run_pipeline_single(tmp_path, monkeypatch, mock_parser):
    reference_archive = {"data": {"energy": 2.0}}
    reference_dir = tmp_path / "data" / "references"
    reference_dir.mkdir(parents=True)
    reference_path = reference_dir / f"{ENTRY_ID}.archive.json"
    reference_path.write_text(json.dumps(reference_archive))

    expected_results = [{"path": "data.energy"}]
    mock_compare = Mock(return_value=expected_results)
    monkeypatch.setattr(pipeline, "compare_dicts", mock_compare)

    comparison_results, error_path = pipeline.run_pipeline_single(
        ENTRY_ID, ignore_paths=["data.metadata"]
    )

    entry_dir = tmp_path / "data" / ENTRY_ID
    archive_path = entry_dir / f"{ENTRY_ID}.archive.json"
    assert json.loads(archive_path.read_text()) == ARCHIVE
    assert error_path == entry_dir / f"{ENTRY_ID}.archive.err"
    assert error_path.read_text() == "Example parser log"
    assert comparison_results == expected_results
    assert mock_parser.call_args_list == [expected_parser_call(entry_dir / MAINFILE)]
    mock_compare.assert_called_once_with(
        ARCHIVE, reference_archive, ignore_paths=["data.metadata"]
    )


def test_skip_compare(monkeypatch, mock_parser):
    mock_compare = Mock()
    monkeypatch.setattr(pipeline, "compare_to_reference", mock_compare)

    comparison_results, error_path = pipeline.run_pipeline_single(
        ENTRY_ID, skip_compare=True
    )

    assert comparison_results == []
    assert error_path.exists()
    mock_compare.assert_not_called()


@pytest.mark.parametrize("absolute_path", [False, True])
def test_run_pipeline_with_local_mainfile(
    tmp_path, make_local_mainfile, mock_downloads, mock_parser, absolute_path
):
    mainfile_path = make_local_mainfile(LOCAL_ENTRY_ID, "nested/simulation.out")
    # Relative paths are now interpreted against the working directory,
    # not against data/<entry-id>/.
    local_mainfile = str(
        mainfile_path if absolute_path else mainfile_path.relative_to(tmp_path)
    )

    comparison_results, error_path = pipeline.run_pipeline_single(
        LOCAL_ENTRY_ID,
        local_mainfile=local_mainfile,
        mainfile_only=True,
        overwrite=False,
        skip_compare=True,
    )

    get, post = mock_downloads
    get.assert_not_called()
    post.assert_not_called()
    assert mock_parser.call_args_list == [expected_parser_call(local_mainfile)]
    assert mainfile_path.read_text() == MAINFILE_CONTENT
    assert comparison_results == []
    entry_dir = tmp_path / "data" / LOCAL_ENTRY_ID
    assert error_path == entry_dir / f"{LOCAL_ENTRY_ID}.archive.err"
    assert error_path.read_text() == "Example parser log"
    assert json.loads(
        (entry_dir / f"{LOCAL_ENTRY_ID}.archive.json").read_text()
    ) == ARCHIVE


@pytest.mark.parametrize("absolute_path", [False, True])
def test_external_mainfile_creates_output_directory(
    tmp_path, mock_downloads, mock_parser, absolute_path
):
    # Regression test: an external input should work on a fresh checkout,
    # even when data/<entry-id>/ has not been created yet.
    mainfile_path = tmp_path / "external" / MAINFILE
    mainfile_path.parent.mkdir()
    mainfile_path.write_text(MAINFILE_CONTENT)
    local_mainfile = str(
        mainfile_path if absolute_path else mainfile_path.relative_to(tmp_path)
    )
    entry_dir = tmp_path / "data" / LOCAL_ENTRY_ID
    assert not entry_dir.exists()

    comparison_results, error_path = pipeline.run_pipeline_single(
        LOCAL_ENTRY_ID, local_mainfile=local_mainfile, skip_compare=True
    )

    get, post = mock_downloads
    get.assert_not_called()
    post.assert_not_called()
    assert mock_parser.call_args_list == [expected_parser_call(local_mainfile)]
    assert mainfile_path.read_text() == MAINFILE_CONTENT
    assert comparison_results == []
    assert error_path == entry_dir / f"{LOCAL_ENTRY_ID}.archive.err"
    assert error_path.read_text() == "Example parser log"
    assert json.loads(
        (entry_dir / f"{LOCAL_ENTRY_ID}.archive.json").read_text()
    ) == ARCHIVE


def test_local_mainfile_cli(
    tmp_path, monkeypatch, make_local_mainfile, mock_downloads, mock_parser,
    mock_sleep, capsys
):
    mainfile_path = make_local_mainfile(LOCAL_ENTRY_ID, "nested/simulation.out")
    relative_path = str(mainfile_path.relative_to(tmp_path))
    monkeypatch.setattr(
        sys, "argv", [
            "pipeline", "--entry-id", LOCAL_ENTRY_ID,
            "--local-mainfile", relative_path, "--skip-compare",
        ]
    )

    cli.main_local()

    get, post = mock_downloads
    get.assert_not_called()
    post.assert_not_called()
    assert mock_parser.call_args_list == [expected_parser_call(relative_path)]
    mock_sleep.assert_called_once_with(1)
    assert json.loads(capsys.readouterr().out) == {
        LOCAL_ENTRY_ID: {
            "comparison_results": [], "errors": "Example parser log"
        }
    }


def test_local_mainfiles_config(
    tmp_path, make_local_mainfile, write_config, mock_downloads, mock_parser,
    mock_sleep, capsys
):
    first_path = make_local_mainfile(LOCAL_ENTRY_ID, "nested/first.out")
    second_path = make_local_mainfile(SECOND_LOCAL_ENTRY_ID, "second.out")
    first_relative = str(first_path.relative_to(tmp_path))
    entries = [LOCAL_ENTRY_ID, SECOND_LOCAL_ENTRY_ID]
    write_config({
        "entry-ids": entries,
        "local-mainfiles": [first_relative, str(second_path)],
        "skip-compare": True,
    })

    cli.main_local()

    get, post = mock_downloads
    get.assert_not_called()
    post.assert_not_called()
    assert mock_parser.call_args_list == [
        expected_parser_call(first_relative), expected_parser_call(second_path)
    ]
    assert mock_sleep.call_args_list == [call(1), call(1)]
    assert list(json.loads(capsys.readouterr().out)) == entries


def test_mixed_local_and_remote_config(
    tmp_path, make_local_mainfile, write_config, mock_downloads,
    mock_parser, mock_sleep, capsys
):
    first_path = make_local_mainfile(LOCAL_ENTRY_ID, "nested/first.out")
    second_path = make_local_mainfile(SECOND_LOCAL_ENTRY_ID, "second.out")
    first_relative = str(first_path.relative_to(tmp_path))
    second_relative = str(second_path.relative_to(tmp_path))
    entries = [LOCAL_ENTRY_ID, ENTRY_ID, SECOND_LOCAL_ENTRY_ID, SECOND_ENTRY_ID]
    write_config({
        "entry-ids": entries,
        # Explicit null and an omitted trailing path both trigger downloads.
        "local-mainfiles": [first_relative, None, second_relative],
        "skip-compare": True,
    })

    cli.main_local()

    get, post = mock_downloads
    assert get.call_args_list == [
        call(RAW_URL), call(f"{BASE_URL}/{SECOND_ENTRY_ID}/raw")
    ]
    post.assert_not_called()
    assert mock_parser.call_args_list == [
        expected_parser_call(first_relative),
        expected_parser_call(tmp_path / "data" / ENTRY_ID / MAINFILE),
        expected_parser_call(second_relative),
        expected_parser_call(tmp_path / "data" / SECOND_ENTRY_ID / MAINFILE),
    ]
    assert mock_sleep.call_args_list == [call(1)] * len(entries)
    results = json.loads(capsys.readouterr().out)
    assert list(results) == entries
    assert all(result["comparison_results"] == [] for result in results.values())
    assert all(result["errors"] == "Example parser log" for result in results.values())


@pytest.mark.parametrize("use_config", [False, True])
def test_ignore_paths(
    tmp_path, monkeypatch, mock_parser, write_config, mock_sleep, capsys, use_config
):
    ignore_paths = ["data.path1", "data.path2"]
    mock_compare = Mock(return_value=[])
    monkeypatch.setattr(pipeline, "compare_to_reference", mock_compare)

    if use_config:
        write_config({"entry-ids": [ENTRY_ID], "ignore-paths": ignore_paths})
    else:
        monkeypatch.setattr(sys, "argv", [
            "pipeline", "--entry-id", ENTRY_ID, "--ignore-paths", *ignore_paths
        ])

    cli.main_local()

    mock_compare.assert_called_once_with(
        ENTRY_ID,
        tmp_path / "data" / ENTRY_ID / f"{ENTRY_ID}.archive.json",
        ignore_paths=ignore_paths,
        references_path="data/references",
    )
    mock_sleep.assert_called_once_with(1)
    results = json.loads(capsys.readouterr().out)
    assert results[ENTRY_ID]["comparison_results"] == []
    assert results[ENTRY_ID]["errors"] == "Example parser log"


@pytest.mark.parametrize("use_config", [False, True], ids=["cli", "config"])
def test_custom_references_path(
    tmp_path, monkeypatch, mock_parser, write_config, capsys, use_config
):
    reference_dir = tmp_path / "custom" / "references"
    reference_dir.mkdir(parents=True)
    (reference_dir / f"{ENTRY_ID}.archive.json").write_text(json.dumps(ARCHIVE))

    if use_config:
        config_path = write_config({
            "entry-ids": [ENTRY_ID],
            "references-path": str(reference_dir),
        })
        args = ["--config", str(config_path), "--references-path", "unused"]
    else:
        args = [
            "--entry-id", ENTRY_ID,
            "--references-path", str(reference_dir.relative_to(tmp_path)),
        ]
    monkeypatch.setattr(sys, "argv", ["pipeline", *args])

    cli.main_local()

    assert json.loads(capsys.readouterr().out) == {
        ENTRY_ID: {"comparison_results": [], "errors": "Example parser log"}
    }


@pytest.mark.parametrize(
    "reference_energy, assert_matches",
    [
        pytest.param(1.0, True, id="matching-archives"),
        pytest.param(2.0, True, id="differences-fail-with-assert"),
        pytest.param(2.0, False, id="differences-are-reported-by-default"),
    ],
)
def test_assert_archive_comparison(
    tmp_path, monkeypatch, mock_parser, write_config, capsys,
    reference_energy, assert_matches,
):
    reference_dir = tmp_path / "data" / "references"
    reference_dir.mkdir(parents=True)
    (reference_dir / f"{ENTRY_ID}.archive.json").write_text(json.dumps(ARCHIVE))
    (reference_dir / f"{SECOND_ENTRY_ID}.archive.json").write_text(
        json.dumps({"data": {"energy": reference_energy}})
    )
    csv_path = tmp_path / "differences.csv"
    config_path = write_config({
        "entry-ids": [ENTRY_ID, SECOND_ENTRY_ID],
        "output-csv-path": str(csv_path),
    })
    if assert_matches:
        monkeypatch.setattr(
            sys, "argv", ["pipeline", "--config", str(config_path), "--assert"]
        )

    has_differences = reference_energy != ARCHIVE["data"]["energy"]
    if assert_matches and has_differences:
        with pytest.raises(AssertionError, match="The comparison discovered differences"):
            cli.main_local()
    else:
        cli.main_local()

    results = json.loads(capsys.readouterr().out)
    assert results[ENTRY_ID]["comparison_results"] == []
    differences = results[SECOND_ENTRY_ID]["comparison_results"]
    assert [difference["path"] for difference in differences] == (
        ["data.energy"] if has_differences else []
    )
    with csv_path.open(newline="") as csv_file:
        reported_differences = [
            (row["entry_id"], row["path"]) for row in DictReader(csv_file)
        ]
    expected_differences = [(SECOND_ENTRY_ID, "data.energy")] if has_differences else []
    assert reported_differences == expected_differences


@pytest.mark.parametrize("continue_on_error", [False, True])
def test_continue_on_error(
    write_config, mock_parser, mock_sleep, capsys, continue_on_error
):
    write_config({
        "entry-ids": [FAILED_ENTRY_ID, ENTRY_ID],
        "skip-compare": True,
        "continue": continue_on_error,
    })

    if continue_on_error:
        cli.main_local()
        captured = capsys.readouterr()
        results = json.loads(captured.out)
        assert FAILED_ENTRY_ID not in results
        assert ENTRY_ID in results
        assert FAILED_ENTRY_ID in captured.err
        assert "Download failed" in captured.err
        mock_parser.assert_called_once()
        assert mock_sleep.call_args_list == [call(1), call(1)]
    else:
        with pytest.raises(requests.HTTPError, match="Download failed"):
            cli.main_local()
        mock_parser.assert_not_called()
        mock_sleep.assert_not_called()


def test_nonzero_parser_exit_reports_stderr(
    tmp_path, monkeypatch, mock_parser, mock_sleep, capsys
):
    mock_parser.return_value = CompletedProcess(
        args=[],
        returncode=1,
        stdout=b"",
        stderr=b"Parser failed",
    )
    monkeypatch.setattr(
        sys, "argv", ["pipeline", "--entry-id", ENTRY_ID, "--skip-compare"]
    )

    with pytest.raises(CalledProcessError) as error:
        cli.main_local()

    entry_dir = tmp_path / "data" / ENTRY_ID
    assert mock_parser.call_args_list == [expected_parser_call(entry_dir / MAINFILE)]
    assert error.value.returncode == 1
    assert not (entry_dir / f"{ENTRY_ID}.archive.json").exists()
    assert not (entry_dir / f"{ENTRY_ID}.archive.err").exists()
    captured = capsys.readouterr()
    assert "Parser failed" in captured.err
    assert captured.out == ""
    mock_sleep.assert_not_called()


def test_invalid_archive_preserves_parser_logs(tmp_path, mock_parser):
    reference_dir = tmp_path / "data" / "references"
    reference_dir.mkdir(parents=True)
    (reference_dir / f"{ENTRY_ID}.archive.json").write_text(json.dumps(ARCHIVE))
    mock_parser.return_value = CompletedProcess(
        args=[],
        returncode=0,
        stdout=b"not valid JSON",
        stderr=b"Example parser log",
    )

    # Comparison still fails if the parser did not produce valid JSON.
    with pytest.raises(json.JSONDecodeError):
        pipeline.run_pipeline_single(ENTRY_ID)

    entry_dir = tmp_path / "data" / ENTRY_ID
    assert (entry_dir / f"{ENTRY_ID}.archive.json").read_text() == "not valid JSON"
    assert (entry_dir / f"{ENTRY_ID}.archive.err").read_text() == "Example parser log"
