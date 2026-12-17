import json
import sys
from csv import DictReader
from unittest.mock import Mock, call

import pytest
import requests
import yaml
from nomad_simulation_test_pipeline import cli, oasis

API_URL = "https://oasis.example.test/api/v1"
ENTRY_ID = "test-entry"
UPLOAD_ID = "test-upload"
ENTRY_URL = f"{API_URL}/entries/{ENTRY_ID}/archive"
UPLOAD_URL = f"{API_URL}/uploads/{UPLOAD_ID}"
AUTHORIZATION = "Bearer test-token"
ARCHIVE = {"data": {"energy": 1.0, "label": "candidate"}}


@pytest.fixture(autouse=True)
def mock_http(monkeypatch, tmp_path):
    def unexpected_request(method, url, _authorization):
        pytest.fail(f"Unexpected HTTP request: {method} {url}")

    request_mock = Mock(side_effect=unexpected_request)

    def send(_session, request, **_kwargs):
        return request_mock(
            request.method, request.url, request.headers.get("Authorization")
        )

    monkeypatch.setattr(requests.Session, "send", send)
    monkeypatch.setenv("NOMAD_PAT", "test-token")
    monkeypatch.setenv("NETRC", str(tmp_path / "netrc"))
    return request_mock


@pytest.fixture(autouse=True)
def mock_sleep(monkeypatch):
    sleep = Mock()
    monkeypatch.setattr(oasis, "sleep", sleep)
    return sleep


@pytest.fixture
def run_oasis(monkeypatch):
    def run(*args):
        monkeypatch.setattr(sys, "argv", ["nomad-simulation-oasis-pipeline", *args])
        cli.main_oasis()

    return run


def api_response(**data):
    response = Mock(spec=requests.Response)
    response.json.return_value = {"data": data}
    return response


def archive_response(*logs):
    return api_response(archive={**ARCHIVE, "processing_logs": list(logs)})


def test_config_reprocesses_upload_before_comparing_archive(
    tmp_path, run_oasis, mock_http, mock_sleep, capsys
):
    reference_dir = tmp_path / "references"
    reference_dir.mkdir()
    (reference_dir / f"{ENTRY_ID}.archive.json").write_text(
        json.dumps({"data": {"energy": 2.0, "label": "reference"}})
    )
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "entry-ids": [ENTRY_ID],
                "project-ids": [UPLOAD_ID],
                "nomad-url": API_URL,
                "references-path": str(reference_dir),
                "ignore-paths": ["data.label"],
                "processing-retries": 2,
                "processing-sleeptime": 3,
            }
        )
    )
    error = {"level": "ERROR", "event": "Parser error"}
    exception = {"level": "EXCEPTION", "event": "Parser exception"}
    warning = {"level": "WARNING", "event": "Parser warning"}
    mock_http.side_effect = [
        api_response(),
        api_response(process_running=True),
        api_response(process_running=False),
        archive_response(error, warning, exception),
    ]

    csv_path = tmp_path / "differences.csv"
    run_oasis(
        "--config", str(config_path),
        "--nomad-url", "https://other.example.test",
        "--output-csv-path", str(csv_path),
    )

    assert mock_http.call_args_list == [
        call("POST", f"{UPLOAD_URL}/action/process", AUTHORIZATION),
        call("GET", UPLOAD_URL, AUTHORIZATION),
        call("GET", UPLOAD_URL, AUTHORIZATION),
        call("GET", ENTRY_URL, AUTHORIZATION),
    ]
    mock_sleep.assert_called_once_with(3)
    result = json.loads(capsys.readouterr().out)[ENTRY_ID]
    assert result["errors"] == [error, exception]
    assert result["comparison_results"] == [
        {"path": "data.energy", "kind": "different", "candidate": 1.0, "reference": 2.0}
    ]
    with csv_path.open(newline="") as csv_file:
        [row] = DictReader(csv_file)
    assert row["entry_id"] == ENTRY_ID
    assert row["path"] == "data.energy"
    assert row["kind"] == "different"


def test_processing_stops_when_retries_are_exhausted(run_oasis, mock_http):
    mock_http.side_effect = [
        api_response(),
        api_response(process_running=True),
        api_response(process_running=True),
    ]

    with pytest.raises(AssertionError, match=f"failed to process project {UPLOAD_ID}"):
        run_oasis(
            "--nomad-url",
            API_URL,
            "--entry-ids",
            ENTRY_ID,
            "--project-ids",
            UPLOAD_ID,
            "--processing-retries",
            "2",
        )

    assert mock_http.call_args_list == [
        call("POST", f"{UPLOAD_URL}/action/process", AUTHORIZATION),
        call("GET", UPLOAD_URL, AUTHORIZATION),
        call("GET", UPLOAD_URL, AUTHORIZATION),
    ]


@pytest.mark.parametrize("continue_on_error", [False, True])
def test_archive_download_failure(run_oasis, mock_http, capsys, continue_on_error):
    failed_id = "failed-entry"
    failed_response = api_response()
    failed_response.raise_for_status.side_effect = requests.HTTPError("Download failed")
    mock_http.side_effect = [failed_response, archive_response()]
    args = [
        "--nomad-url",
        API_URL,
        "--entry-ids",
        failed_id,
        ENTRY_ID,
        "--skip-compare",
    ]
    expected_calls = [
        call("GET", f"{API_URL}/entries/{failed_id}/archive", AUTHORIZATION),
    ]

    if continue_on_error:
        run_oasis(*args, "--continue")
        captured = capsys.readouterr()
        assert json.loads(captured.out) == {
            ENTRY_ID: {"comparison_results": [], "errors": []},
        }
        assert failed_id in captured.err
        assert "Download failed" in captured.err
        expected_calls.append(call("GET", ENTRY_URL, AUTHORIZATION))
    else:
        with pytest.raises(requests.HTTPError, match="Download failed"):
            run_oasis(*args)

    assert mock_http.call_args_list == expected_calls


def test_create_reference_respects_overwrite(tmp_path, run_oasis, mock_http, capsys):
    reference_path = tmp_path / f"{ENTRY_ID}.archive.json"
    old_archive = {"data": {"energy": 2.0}}
    reference_path.write_text(json.dumps(old_archive))
    error = {"level": "ERROR", "event": "Parser error"}
    warning = {"level": "WARNING", "event": "Parser warning"}
    info = {"level": "INFO", "event": "Parser info"}
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "nomad-url": API_URL,
                "references-path": str(tmp_path),
            }
        )
    )
    args = [
        "--config",
        str(config_path),
        "--create-reference",
        "--reference-entry-id",
        ENTRY_ID,
    ]
    mock_http.side_effect = [archive_response()]

    with pytest.raises(FileExistsError):
        run_oasis(*args)
    assert json.loads(reference_path.read_text()) == old_archive

    mock_http.reset_mock()
    mock_http.side_effect = [archive_response(error, warning, info)]
    run_oasis(*args, "--overwrite")

    mock_http.assert_called_once_with("GET", ENTRY_URL, AUTHORIZATION)
    assert json.loads(reference_path.read_text()) == ARCHIVE
    captured = capsys.readouterr()
    assert "Parser error" in captured.err
    assert "Parser warning" in captured.err
    assert "Parser info" not in captured.err


def test_assert_reports_archive_differences(tmp_path, run_oasis, mock_http, capsys):
    (tmp_path / f"{ENTRY_ID}.archive.json").write_text(
        json.dumps({"data": {"energy": 2.0, "label": "candidate"}})
    )
    mock_http.side_effect = [archive_response()]

    with pytest.raises(AssertionError, match="The comparison discovered differences"):
        run_oasis(
            "--nomad-url",
            API_URL,
            "--entry-ids",
            ENTRY_ID,
            "--references-path",
            str(tmp_path),
            "--assert",
        )

    result = json.loads(capsys.readouterr().out)[ENTRY_ID]
    assert [item["path"] for item in result["comparison_results"]] == ["data.energy"]


def test_missing_token_prevents_download(monkeypatch, run_oasis, mock_http):
    monkeypatch.delenv("NOMAD_PAT")

    with pytest.raises(oasis.PATError, match="NOMAD_PAT"):
        run_oasis("--nomad-url", API_URL, "--entry-ids", ENTRY_ID, "--skip-compare")

    mock_http.assert_not_called()
