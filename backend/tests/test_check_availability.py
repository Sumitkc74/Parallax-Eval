"""Strictness tests for scripts/check_availability.py.

A generic HTTP 200 must never pass any check: the UI HTML must
contain the Flutter bootstrap markers, and the API/READY checks
need a JSON object with the exact expected status ("ok" /
"ready"). No network: urllib.request.urlopen is monkeypatched.
"""
import importlib.util
import io
import json
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_availability.py"
_spec = importlib.util.spec_from_file_location("check_availability", _SCRIPT)
ca = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ca)


class _Resp(io.BytesIO):
    def __init__(self, body, status=200):
        super().__init__(body if isinstance(body, bytes) else body.encode())
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _serve(monkeypatch, routes):
    """routes: url -> (status, body). Records requested URLs."""
    seen = []

    def fake_urlopen(req, timeout=None):
        seen.append(req.full_url)
        status, body = routes[req.full_url]
        if status >= 400:
            import urllib.error
            raise urllib.error.HTTPError(
                req.full_url, status, "err", None, io.BytesIO(b""))
        return _Resp(body, status)

    monkeypatch.setattr(ca.urllib.request, "urlopen", fake_urlopen)
    return seen


UI = "https://ui.example/"
API = "https://api.example/health"
READY = "https://api.example/ready"
OK_ROUTES = {
    UI: (200, "<html><title>Parallax-Eval</title>"
              '<script src="flutter_bootstrap.js" async></script>'
              "</html>"),
    API: (200, json.dumps({"status": "ok", "version": "0.1.0"})),
    READY: (200, json.dumps({"status": "ready", "database": "connected"})),
}


def _run(monkeypatch, capsys, routes, extra=()):
    seen = _serve(monkeypatch, routes)
    code = ca.main(["--ui-url", UI, "--api-url", API, *extra])
    return code, seen, capsys.readouterr().out


def test_all_pass_and_ready_url_derived(monkeypatch, capsys):
    code, seen, out = _run(monkeypatch, capsys, OK_ROUTES)
    assert code == 0
    assert seen == [UI, API, READY]  # /ready derived from /health
    assert "OK   API" in out and "OK   READY" in out


def test_derive_ready_url():
    assert ca.derive_ready_url(API) == READY
    assert ca.derive_ready_url("http://127.0.0.1:8000/health") == \
        "http://127.0.0.1:8000/ready"
    assert ca.derive_ready_url("https://api.example/api/health?x=1") == \
        "https://api.example/api/ready"


@pytest.mark.parametrize("body", [
    "not json at all",                       # malformed JSON
    "<html>generic 200 page</html>",         # generic 200, wrong service
    json.dumps(["ok"]),                      # JSON, but not an object
    json.dumps({"version": "0.1.0"}),        # missing status
    json.dumps({"status": "degraded"}),      # wrong status
    json.dumps({"status": "ready"}),         # ready is not ok
    json.dumps({"status": "OK"}),            # case must match exactly
])
def test_api_200_without_exact_ok_fails(monkeypatch, capsys, body):
    routes = {**OK_ROUTES, API: (200, body)}
    code, _, out = _run(monkeypatch, capsys, routes)
    assert code == 1
    assert "DOWN API" in out


@pytest.mark.parametrize("body,status", [
    ("not json", 200),                                    # malformed
    (json.dumps({"database": "connected"}), 200),         # missing status
    (json.dumps({"status": "unready"}), 200),             # unready, HTTP 200
    (json.dumps({"status": "ok"}), 200),                  # ok is not ready
    (json.dumps({"status": "unready"}), 503),             # real unready
])
def test_ready_without_exact_ready_fails(monkeypatch, capsys, body, status):
    routes = {**OK_ROUTES, READY: (status, body)}
    code, _, out = _run(monkeypatch, capsys, routes)
    assert code == 1
    assert "DOWN READY" in out
    assert "OK   API" in out  # reported separately from API


def test_expected_down_covers_api_and_ready(monkeypatch, capsys):
    routes = {**OK_ROUTES, API: (503, ""), READY: (503, "")}
    code, _, out = _run(monkeypatch, capsys, routes,
                        ["--expect-api-down-until", "2999-01-01"])
    assert code == 0
    assert "WAIT API" in out and "WAIT READY" in out


def test_expected_down_does_not_mask_ready_when_api_up(monkeypatch, capsys):
    # API alive but database unready inside the suspension window is
    # a real problem, not the known suspension.
    routes = {**OK_ROUTES,
              READY: (200, json.dumps({"status": "unready"}))}
    code, _, out = _run(monkeypatch, capsys, routes,
                        ["--expect-api-down-until", "2999-01-01"])
    assert code == 1
    assert "DOWN READY" in out


def test_ready_can_be_skipped(monkeypatch, capsys):
    routes = {UI: OK_ROUTES[UI], API: OK_ROUTES[API]}
    code, seen, _ = _run(monkeypatch, capsys, routes, ["--ready-url", ""])
    assert code == 0
    assert seen == [UI, API]


def test_json_output_has_three_checks(monkeypatch, capsys):
    code, _, out = _run(monkeypatch, capsys, OK_ROUTES, ["--json"])
    payload = json.loads(out)
    assert code == 0 and payload["ok"] is True
    assert [c["name"] for c in payload["checks"]] == ["UI", "API", "READY"]
    assert all(c["expected_down"] is False for c in payload["checks"])


def test_bad_ready_url_is_exit_2(monkeypatch, capsys):
    _serve(monkeypatch, OK_ROUTES)
    assert ca.main(["--ready-url", "ftp://x/ready"]) == 2


@pytest.mark.parametrize("body", [
    "<html>generic 200 page</html>",          # neither marker
    "<html><title>Parallax-Eval</title></html>",  # no bootstrap
    '<script src="flutter_bootstrap.js"></script>',  # no title
    json.dumps({"status": "ok"}),             # API JSON on UI URL
    "",                                       # empty 200
])
def test_ui_200_without_flutter_markers_fails(monkeypatch, capsys, body):
    routes = {**OK_ROUTES, UI: (200, body)}
    code, _, out = _run(monkeypatch, capsys, routes)
    assert code == 1
    assert "DOWN UI" in out and "marker" in out
    assert "OK   API" in out  # UI failure reported separately


def test_ui_markers_are_case_insensitive(monkeypatch, capsys):
    routes = {**OK_ROUTES, UI: (200, "PARALLAX-EVAL FLUTTER_BOOTSTRAP.JS")}
    code, _, out = _run(monkeypatch, capsys, routes)
    assert code == 0 and "Flutter bootstrap markers present" in out


def test_no_ui_markers_allows_plain_200(monkeypatch, capsys):
    routes = {**OK_ROUTES, UI: (200, "<html>local backend root</html>")}
    code, _, out = _run(monkeypatch, capsys, routes, ["--no-ui-markers"])
    assert code == 0 and "OK   UI" in out


def test_custom_ui_marker_replaces_defaults(monkeypatch, capsys):
    routes = {**OK_ROUTES, UI: (200, "<html>custom-shell</html>")}
    code, _, _ = _run(monkeypatch, capsys, routes,
                      ["--ui-marker", "custom-shell"])
    assert code == 0
    code, _, out = _run(monkeypatch, capsys, routes,
                        ["--ui-marker", "absent-marker"])
    assert code == 1 and "absent-marker" in out


def test_conflicting_ui_marker_flags_are_exit_2(monkeypatch, capsys):
    _serve(monkeypatch, OK_ROUTES)
    assert ca.main(["--no-ui-markers", "--ui-marker", "x"]) == 2
    assert ca.main(["--ui-marker", "  "]) == 2
