import json
import sys
import zipfile
from io import BytesIO
from subprocess import CompletedProcess
from unittest.mock import Mock

import pytest
import requests
import yaml

from nomad_simulation_test_pipeline import main as pipeline

ENTRY_ID = "test-entry"
FAILED_ENTRY_ID = "failed-entry"
MAINFILE = "simulation.out"
MAINFILE_CONTENT = "Example simulation output"
ARCHIVE = {"data": {"energy": 1.0}}

BASE_URL = "https://nomad-lab.eu/backend/api/v1/entries"
RAW_URL = f"{BASE_URL}/{ENTRY_ID}/raw"
MAINFILE_URL = f"{RAW_URL}/{MAINFILE}"


# Fixtures


@pytest.fixture(autouse=True)
def working_directory(tmp_path, monkeypatch):
    """Run each test in an isolated temporary directory."""
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def mock_downloads(monkeypatch):
    """Mock NOMAD API requests for metadata and raw files."""

    # Create an in-memory ZIP archive.
    buffer = BytesIO()

    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(MAINFILE, MAINFILE_CONTENT)
        archive.writestr("auxiliary.txt", "Additional simulation data")
        archive.writestr(
            "manifest.json",
            json.dumps([{"mainfile": MAINFILE}]),
        )

    # Mock the metadata query.
    post = Mock()
    post.return_value.json.return_value = {
        "data": [
            {
                "entry_id": ENTRY_ID,
                "mainfile": MAINFILE,
            }
        ]
    }

    # Mock an unsuccessful download.
    failed_response = Mock()
    failed_response.raise_for_status.side_effect = requests.HTTPError(
        "Download failed"
    )

    responses = {
        RAW_URL: Mock(content=buffer.getvalue()),
        MAINFILE_URL: Mock(text=MAINFILE_CONTENT),
        f"{BASE_URL}/{FAILED_ENTRY_ID}/raw": failed_response,
    }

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


# Tests


@pytest.mark.parametrize("mainfile_only", [False, True])
def test_prepare_files(tmp_path, mock_downloads, mainfile_only):
    get, post = mock_downloads

    mainfile_path = pipeline.prepare_files(
        ENTRY_ID,
        mainfile_only=mainfile_only,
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
def test_overwrite(mock_downloads, mainfile_only):
    mainfile_path = pipeline.prepare_files(
        ENTRY_ID,
        mainfile_only=mainfile_only,
    )

    mainfile_path.write_text("Old content")

    with pytest.raises(FileExistsError):
        pipeline.prepare_files(
            ENTRY_ID,
            mainfile_only=mainfile_only,
            overwrite=False,
        )

    pipeline.prepare_files(
        ENTRY_ID,
        mainfile_only=mainfile_only,
        overwrite=True,
    )

    assert mainfile_path.read_text() == MAINFILE_CONTENT


def test_run_pipeline_single(
    tmp_path,
    monkeypatch,
    mock_downloads,
    mock_parser,
):
    reference_archive = {"data": {"energy": 2.0}}
    reference_dir = tmp_path / "data" / "references"
    reference_dir.mkdir(parents=True)

    reference_path = reference_dir / f"{ENTRY_ID}.archive.json"
    reference_path.write_text(json.dumps(reference_archive))

    expected_results = [{"path": "data.energy"}]

    mock_compare = Mock(return_value=expected_results)
    monkeypatch.setattr(pipeline, "compare_dicts", mock_compare)

    comparison_results, error_path = pipeline.run_pipeline_single(
        ENTRY_ID,
        ignore_paths=["data.metadata"],
    )

    entry_dir = tmp_path / "data" / ENTRY_ID
    archive_path = entry_dir / f"{ENTRY_ID}.archive.json"

    assert json.loads(archive_path.read_text()) == ARCHIVE
    assert error_path == entry_dir / f"{ENTRY_ID}.archive.err"
    assert error_path.read_text() == "Example parser log"
    assert comparison_results == expected_results

    mock_parser.assert_called_once_with(
        ["nomad", "parse", str(entry_dir / MAINFILE), "--show-archive"],
        capture_output=True,
        check=True,
    )

    mock_compare.assert_called_once_with(
        reference_archive,
        ARCHIVE,
        ignore_paths=["data.metadata"],
    )


def test_skip_compare(monkeypatch, mock_downloads, mock_parser):
    mock_compare = Mock()
    monkeypatch.setattr(pipeline, "compare_to_reference", mock_compare)

    comparison_results, error_path = pipeline.run_pipeline_single(
        ENTRY_ID,
        skip_compare=True,
    )

    assert comparison_results == []
    assert error_path.exists()

    mock_compare.assert_not_called()


@pytest.mark.parametrize("use_config", [False, True])
def test_ignore_paths(
    tmp_path,
    monkeypatch,
    mock_downloads,
    mock_parser,
    capsys,
    use_config,
):
    ignore_paths = ["data.path1", "data.path2"]

    mock_compare = Mock(return_value=[])
    monkeypatch.setattr(pipeline, "compare_to_reference", mock_compare)

    if use_config:
        config_path = tmp_path / "config.yaml"
        config_path.write_text(
            yaml.safe_dump(
                {
                    "entry-ids": [ENTRY_ID],
                    "ignore-paths": ignore_paths,
                }
            )
        )

        args = ["pipeline", "--config", str(config_path)]

    else:
        args = [
            "pipeline",
            "--entry-id",
            ENTRY_ID,
            "--ignore-paths",
            *ignore_paths,
        ]

    monkeypatch.setattr(sys, "argv", args)

    pipeline.main()

    mock_compare.assert_called_once_with(
        ENTRY_ID,
        tmp_path / "data" / ENTRY_ID / f"{ENTRY_ID}.archive.json",
        ignore_paths=ignore_paths,
    )

    results = json.loads(capsys.readouterr().out)

    assert results[ENTRY_ID]["comparsion_results"] == []
    assert results[ENTRY_ID]["errors"] == "Example parser log"


@pytest.mark.parametrize("continue_on_error", [False, True])
def test_continue_on_error(
    tmp_path,
    monkeypatch,
    mock_downloads,
    mock_parser,
    capsys,
    continue_on_error,
):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "entry-ids": [FAILED_ENTRY_ID, ENTRY_ID],
                "skip-compare": True,
                "continue": continue_on_error,
            }
        )
    )

    monkeypatch.setattr(
        sys,
        "argv",
        ["pipeline", "--config", str(config_path)],
    )

    if continue_on_error:
        pipeline.main()

        captured = capsys.readouterr()
        results = json.loads(captured.out)

        assert FAILED_ENTRY_ID not in results
        assert ENTRY_ID in results
        assert FAILED_ENTRY_ID in captured.err
        assert "Download failed" in captured.err

        mock_parser.assert_called_once()

    else:
        with pytest.raises(requests.HTTPError, match="Download failed"):
            pipeline.main()

        mock_parser.assert_not_called()