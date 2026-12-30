import io
import json
from urllib.error import HTTPError

import pytest

from app.cli.client import ApiError
from app.cli.main import main


def test_watch_caps_sleep_at_deadline(monkeypatch, capsys):
    client = FakeClient()
    client.status_responses = [{"status": "running"}]
    clock = iter([0, 0, 0.5, 2])
    sleeps = []
    monkeypatch.setattr("app.cli.main.time.monotonic", lambda: next(clock))
    monkeypatch.setattr("app.cli.main.time.sleep", sleeps.append)
    code = main(
        ["watch", "--audit-id", "audit-1", "--interval", "30", "--timeout", "2"],
        client=client,
    )
    assert code == 4
    assert sleeps == [1.5]
    assert "timed out" in capsys.readouterr().err


class FakeClient:
    def __init__(self) -> None:
        self.created_payloads = []
        self.status_responses = []
        self.report_response = {}

    def create_audit(self, payload):
        self.created_payloads.append(payload)
        return {"audit_id": "audit-1", "status": "running"}

    def get_status(self, audit_id):
        assert audit_id == "audit-1"
        if self.status_responses:
            return self.status_responses.pop(0)
        return {
            "audit_id": audit_id,
            "audit_mode": "full",
            "status": "passed",
            "profile": "python-basic",
            "summary": {
                "passed_steps": 1,
                "failed_steps": 0,
                "quality": {
                    "gate": {"status": "pass"},
                    "confidence": {"level": "high", "score": 1.0},
                },
                "artifacts": {"report_markdown": "tmp/audits/audit-1/report.md"},
            },
            "steps": [{"name": "api_acceptance", "status": "passed"}],
        }

    def get_report(self, audit_id):
        assert audit_id == "audit-1"
        return self.report_response


@pytest.mark.parametrize("repo", ["", "   "])
def test_blank_repo_does_not_submit_current_directory(repo, tmp_path, capsys):
    api_doc = tmp_path / "api.md"
    api_doc.write_text("# API", encoding="utf-8")
    client = FakeClient()
    code = main(["audit", "--repo", repo, "--api-doc-file", str(api_doc)], client=client)
    assert code == 2
    assert "--repo must not be blank" in capsys.readouterr().err
    assert not client.created_payloads


def test_cli_audit_builds_full_request(tmp_path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    api_doc = tmp_path / "api.md"
    api_doc.write_text("# API", encoding="utf-8")
    client = FakeClient()

    code = main(
        [
            "audit",
            "--repo",
            str(repo),
            "--api-doc-file",
            str(api_doc),
            "--mode",
            "full",
        ],
        client=client,
    )

    assert code == 0
    assert client.created_payloads[0]["repo"] == str(repo)
    assert client.created_payloads[0]["audit_mode"] == "full"
    assert client.created_payloads[0]["api_document_markdown"] == "# API"
    assert client.created_payloads[0]["llm_mock_profile"] == "generic-agent"
    assert "audit_id: audit-1" in capsys.readouterr().out


def test_change_mode_rejects_blank_base_commit(tmp_path, capsys):
    doc = tmp_path / "api.md"
    doc.write_text("# API", encoding="utf-8")
    client = FakeClient()
    args = ["audit", "--repo", str(tmp_path), "--api-doc-file", str(doc)]
    assert main(args + ["--mode", "change", "--base-commit", "  "], client=client) == 2
    assert "requires --base-commit" in capsys.readouterr().err
    assert not client.created_payloads


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_cli_audit_reads_patch_file_for_change_mode(tmp_path, encoding):
    repo = tmp_path / "repo"
    repo.mkdir()
    api_doc = tmp_path / "api.md"
    api_doc.write_text("# API", encoding=encoding)
    patch = tmp_path / "input.patch"
    patch.write_text("diff --git a/app.py b/app.py\n", encoding=encoding)
    client = FakeClient()

    code = main(
        [
            "audit",
            "--repo",
            str(repo),
            "--api-doc-file",
            str(api_doc),
            "--mode",
            "change",
            "--base-commit",
            " main ",
            "--patch-file",
            str(patch),
        ],
        client=client,
    )

    assert code == 0
    assert client.created_payloads[0]["base_commit"] == "main"
    assert client.created_payloads[0]["api_document_markdown"] == "# API"
    assert client.created_payloads[0]["patch"] == "diff --git a/app.py b/app.py\n"


def test_cli_audit_reports_api_doc_directory_without_traceback(tmp_path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    api_doc_dir = tmp_path / "api-docs"
    api_doc_dir.mkdir()

    code = main(
        ["audit", "--repo", str(repo), "--api-doc-file", str(api_doc_dir)],
        client=FakeClient(),
    )

    assert code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "api doc file is not a file" in output.err


def test_cli_audit_reports_non_utf8_api_doc_without_traceback(tmp_path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    api_doc = tmp_path / "api.md"
    api_doc.write_bytes(b"\xff")

    code = main(
        ["audit", "--repo", str(repo), "--api-doc-file", str(api_doc)],
        client=FakeClient(),
    )

    assert code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "api doc file cannot be read as UTF-8" in output.err


def test_cli_status_formats_task_status(capsys):
    client = FakeClient()

    code = main(["status", "--audit-id", "audit-1"], client=client)

    assert code == 0
    output = capsys.readouterr().out
    assert "Audit Status" in output
    assert "gate: pass" in output


@pytest.mark.parametrize(
    "artifacts,expected_path",
    [
        ({"report_json": "tmp/report.json"}, "tmp/report.json"),
        ({"report_markdown": "tmp/report.md", "report_json": "tmp/report.json"}, "tmp/report.md"),
    ],
)
def test_cli_watch_stops_when_task_completes(capsys, artifacts, expected_path):
    client = FakeClient()
    client.status_responses = [
        {
            "audit_id": "audit-1",
            "audit_mode": "full",
            "status": "running",
            "profile": "python-basic",
            "summary": {},
            "steps": [{"name": "python_compile", "status": "passed"}],
        },
        {
            "audit_id": "audit-1",
            "audit_mode": "full",
            "status": "passed",
            "profile": "python-basic",
            "summary": {
                "quality": {
                    "gate": {"status": "pass"},
                    "confidence": {"level": "high", "score": 1.0},
                },
                "artifacts": artifacts,
            },
            "steps": [{"name": "api_acceptance", "status": "passed"}],
        },
    ]

    code = main(
        ["watch", "--audit-id", "audit-1", "--interval", "1", "--timeout", "5"],
        client=client,
    )

    assert code == 0
    output = capsys.readouterr().out
    assert "running" in output
    assert "Audit completed" in output
    assert f"report: {expected_path}" in output.splitlines()


def test_cli_returns_nonzero_for_api_error(capsys):
    class ErrorClient(FakeClient):
        def get_status(self, audit_id):
            raise ApiError(20001, "audit not found")

    code = main(["status", "--audit-id", "audit-1"], client=ErrorClient())

    assert code == 1
    assert "code: 20001" in capsys.readouterr().err


@pytest.mark.parametrize("payload", [None, [], {"code": 0, "data": ["sample"]}])
def test_cli_rejects_unexpected_json_response_types(monkeypatch, capsys, payload):
    def respond(request, timeout):
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr("app.cli.client.urlopen", respond)
    code = main(["status", "--audit-id", "audit-1", "--json"])

    assert code == 3
    output = capsys.readouterr()
    assert output.out == ""
    assert "expected a JSON object" in output.err


@pytest.mark.parametrize("body", [b"sample upstream text", b"\xffsample upstream text"])
def test_cli_handles_invalid_json_without_echoing_response(monkeypatch, capsys, body):
    monkeypatch.setattr("app.cli.client.urlopen", lambda request, timeout: io.BytesIO(body))

    code = main(["status", "--audit-id", "audit-1", "--json"])

    assert code == 3
    output = capsys.readouterr()
    assert output.out == ""
    assert "invalid UTF-8 JSON response" in output.err
    assert "sample upstream text" not in output.err


@pytest.mark.parametrize("status", [403, 502])
def test_cli_reports_http_status_without_echoing_response(monkeypatch, capsys, status):
    body = io.BytesIO(b"sample upstream content")

    def respond(request, timeout):
        raise HTTPError(request.full_url, status, "sample upstream reason", {}, body)

    monkeypatch.setattr("app.cli.client.urlopen", respond)
    code = main(["status", "--audit-id", "audit-1", "--json"])

    assert code == 3
    assert body.closed
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.splitlines() == ["Error", f"msg: HTTP {status}"]


def test_cli_watch_json_skips_progress_formatting(monkeypatch, capsys):
    def unexpected_tick(*args):
        pytest.fail("JSON mode should skip the progress formatter")

    monkeypatch.setattr("app.cli.main.format_watch_tick", unexpected_tick)
    code = main(["watch", "--audit-id", "audit-1", "--json"], client=FakeClient())

    assert code == 0
    output = capsys.readouterr()
    assert json.loads(output.out)["status"] == "passed"
    assert output.err == ""


def test_cli_json_outputs_raw_response(capsys):
    client = FakeClient()

    code = main(["status", "--audit-id", "audit-1", "--json"], client=client)

    assert code == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["audit_id"] == "audit-1"


def test_cli_server_trims_values_and_skips_blank_overrides(monkeypatch):
    from app.cli.main import DEFAULT_SERVER, build_parser, resolve_server

    args = build_parser().parse_args(["status", "--audit-id", "audit-1", "--server", "  "])
    monkeypatch.setenv("AUDIT_HARNESS_SERVER", "  http://env.test  ")
    assert resolve_server(args) == "http://env.test"
    monkeypatch.setenv("AUDIT_HARNESS_SERVER", "  ")
    assert resolve_server(args) == DEFAULT_SERVER
    args.server = " http://cli.test "
    assert resolve_server(args) == "http://cli.test"


@pytest.mark.parametrize("command", ["status", "watch", "report"])
def test_cli_trims_audit_id_and_rejects_blank_values(command, capsys):
    from app.cli.main import build_parser

    parser = build_parser()
    args = parser.parse_args([command, "--audit-id", " audit-1\n"])
    assert args.audit_id == "audit-1"
    with pytest.raises(SystemExit) as error:
        parser.parse_args([command, "--audit-id", "  "])
    assert error.value.code == 2
    assert "audit ID must not be blank" in capsys.readouterr().err


def test_cli_server_env_var_is_used(monkeypatch):
    monkeypatch.setenv("AUDIT_HARNESS_SERVER", "http://example.test")

    from app.cli.main import build_parser, resolve_server

    args = build_parser().parse_args(["status", "--audit-id", "audit-1"])

    assert resolve_server(args) == "http://example.test"
