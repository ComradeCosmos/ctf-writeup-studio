import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.websockets import WebSocketDisconnect

from app import main
from app.api import integrations
from app.core import access
from app.core.config import settings
from app.core.database import Base, get_db
from app.services.local_runner import LocalRunnerService
from app.services.tool_policy import ToolArgsError, check_args

TOKEN = "test-token-" + "x" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
RUN_LOCAL = "/api/v1/sessions/run-local"
RUN_TOOL = "/api/v1/integrations/run-tool"
HISTORY = "/api/v1/sessions/real-shell-history"
COMMAND = {"session_id": "S", "challenge_id": "C", "command": "echo hi"}


@pytest.fixture
def calls(monkeypatch):
    """Records what would have been run. Nothing is executed."""
    made = []

    def execute(command, **kwargs):
        made.append(command)
        return {"stdout": "hi", "stderr": "", "exit_code": 0, "duration_ms": 1, "cwd": "", "sha256_hash": "0" * 64}

    def run(cmd, **kwargs):
        made.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    monkeypatch.setattr(LocalRunnerService, "execute_command", staticmethod(execute))
    monkeypatch.setattr(LocalRunnerService, "get_real_host_history", staticmethod(lambda limit=50: []))
    monkeypatch.setattr(integrations.subprocess, "run", run)
    monkeypatch.setattr(integrations, "detect_installed_tools", lambda: [
        {"id": t, "installed": True, "path": t} for t in ("nmap", "curl", "tshark", "python")])
    return made


@pytest.fixture
def client(monkeypatch, calls):
    monkeypatch.setattr(settings, "LOCAL_AGENT_TOKEN", TOKEN)
    monkeypatch.setattr(settings, "ENABLE_TOOL_RUNNER", True)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    make_session = sessionmaker(bind=engine)

    def database():
        db = make_session()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[get_db] = database
    yield TestClient(main.app, base_url="http://localhost:8000")
    main.app.dependency_overrides.clear()


def tool(client, tool_id, *args, **headers):
    return client.post(RUN_TOOL, json={"tool_id": tool_id, "args": list(args), "save_to_vault": False},
                       headers={**AUTH, **headers})


@pytest.mark.parametrize("headers", [
    {}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "}, {"Authorization": TOKEN},
    {"Authorization": "Bearer ctf-local-agent-token-9842"},
])
def test_commands_and_history_need_the_token(client, calls, headers):
    assert client.post(RUN_LOCAL, json=COMMAND, headers=headers).status_code == 401
    assert client.post(RUN_TOOL, json={"tool_id": "nmap", "args": ["--version"]}, headers=headers).status_code == 401
    assert client.get(HISTORY, headers=headers).status_code == 401
    assert calls == []


def test_terminal_works_with_the_token(client, calls):
    response = client.post(RUN_LOCAL, json=COMMAND, headers={**AUTH, "Origin": "http://localhost:8000"})
    assert response.status_code == 200, response.text
    assert calls == ["echo hi"]
    assert client.get(HISTORY, headers=AUTH).status_code == 200


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://localhost:9999",
                                    "http://localhost:8000.evil.example"])
def test_other_websites_are_refused(client, calls, origin):
    headers = {**AUTH, "Origin": origin}
    assert client.post(RUN_LOCAL, json=COMMAND, headers=headers).status_code == 403
    # A form post reaches the server without a CORS preflight
    ingest = client.post("/api/v1/integrations/burp/import", files={"file": ("a.xml", b"<items/>")}, headers=headers)
    assert ingest.status_code == 403
    preflight = client.options(RUN_LOCAL, headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in preflight.headers
    assert calls == []


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "192.168.1.5:8000", ""])
def test_unknown_hosts_are_refused(client, host):
    assert client.get("/api/health", headers={"Host": host}).status_code == 403


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "LOCALHOST"])
def test_local_hosts_are_allowed(client, host):
    assert client.get("/api/health", headers={"Host": host}).status_code == 200


def test_dev_server_is_allowed(client):
    headers = {**AUTH, "Host": "127.0.0.1:8000", "Origin": "http://localhost:5173"}
    assert client.post(RUN_LOCAL, json=COMMAND, headers=headers).status_code == 200


def test_websocket_refuses_other_websites(client):
    url = "ws://localhost:8000/ws/terminal"
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(url, headers={"Origin": "https://evil.example"}):
            pass
    with client.websocket_connect(url, headers={"Origin": "http://localhost:8000"}) as ws:
        ws.send_json({"a": 1})
        assert ws.receive_json() == {"a": 1}


def test_tool_runner_is_off_by_default(client, calls, monkeypatch):
    assert type(settings).model_fields["ENABLE_TOOL_RUNNER"].default is False
    monkeypatch.setattr(settings, "ENABLE_TOOL_RUNNER", False)
    assert tool(client, "nmap", "--version").status_code == 403
    assert calls == []


@pytest.mark.parametrize("args", [
    ("python", "-c", "print(1)"), ("python", "--version"), ("bash", "-c", "id"),
    ("nmap", "--script", "x.nse", "127.0.0.1"), ("nmap", "-oN", "out", "127.0.0.1"), ("nmap", "-iL", "file"),
    ("nmap", "-sn"), ("nmap", "-p", "--script=x", "127.0.0.1"), ("nmap", "127.0.0.1\n--script=x"),
    ("curl", "-o", "f", "http://a.test"), ("curl", "file:///etc/passwd"), ("curl", "-K", "f"),
    ("curl", "-d", "@f", "http://a.test"), ("curl", "-Iof", "http://a.test"), ("curl", "http://a.test", "http://b.test"),
    ("tshark", "-X", "lua_script:x.lua"), ("tshark", "-r", "f"), ("tshark", "-i", "1", "-w", "f"),
    ("tshark", "-i", "1", "-c", "5000"), ("tshark", "-i", "-", "-c", "5"),
])
def test_unsafe_tool_options_are_refused(client, calls, args):
    assert tool(client, *args).status_code == 400
    assert calls == []


@pytest.mark.parametrize("args", [
    ("nmap", "--version"), ("nmap", "-sV", "-p", "22,80,8000-8100", "10.10.10.5"), ("nmap", "-sn", "10.10.10.0/24"),
    ("tshark", "--version"), ("tshark", "-D"), ("tshark", "-i", "eth0", "-c", "50"),
])
def test_normal_tool_use_works(client, calls, args):
    assert tool(client, *args).status_code == 200
    assert calls == [list(args)]


def test_curl_ignores_the_users_config_file(client, calls):
    assert tool(client, "curl", "-I", "http://127.0.0.1:8000/docs").status_code == 200
    assert calls == [["curl", "-q", "-I", "http://127.0.0.1:8000/docs"]]


def test_too_many_arguments():
    with pytest.raises(ToolArgsError):
        check_args("nmap", ["-n"] * 10 + ["127.0.0.1"])


@pytest.mark.parametrize("script, params", [
    ("burp-extension", {"challenge_id": 'x"\nimport os #'}), ("burp-extension", {"competition_id": 'x"'}),
    ("burp-extension", {"challenge_id": "x\n"}), ("burp-extension", {"api_url": 'http://a.test/"\nimport os #'}),
    ("wireshark-pipe", {"challenge_id": 'x"; id; "'}), ("wireshark-pipe", {"competition_id": "$(id)", "shell": "bash"}),
])
def test_code_cannot_be_added_to_connector_scripts(client, script, params):
    assert client.get(f"/api/v1/integrations/connectors/{script}", params=params).status_code == 422


def test_connector_scripts_include_the_challenge(client):
    params = {"competition_id": "COMP-1", "challenge_id": "CHAL-WEB-001"}
    burp = client.get("/api/v1/integrations/connectors/burp-extension", params=params).text
    compile(burp, "extension", "exec")
    assert 'CHALLENGE_ID = "CHAL-WEB-001"' in burp
    pipe = client.get("/api/v1/integrations/connectors/wireshark-pipe", params={**params, "shell": "bash"}).text
    assert 'challenge_id=CHAL-WEB-001"' in pipe


@pytest.mark.parametrize("response, shown", [
    ("HTTP/1.1 404 Not Found\r\nContent-Type: text/html; charset=utf-8\r\n\r\nno", "- **Status**: `404` | **MIME**: `text/html`"),
    ("HTTP/2 200 OK\r\ncontent-type: application/json\r\n\r\n{}", "- **Status**: `200` | **MIME**: `application/json`"),
    ("", "- **Status**: `N/A` | **MIME**: `unknown`"),
])
def test_burp_item_shows_status_and_type(client, response, shown):
    pair = {"request": "GET /a HTTP/1.1\r\nHost: t.test\r\n\r\n", "response": response, "url": "http://t.test"}
    assert shown in client.post("/api/v1/integrations/burp/raw-pair", json=pair).json()["markdown"]


def test_token_is_random_and_kept(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "LOCAL_AGENT_TOKEN", "")
    first = access.load_token(tmp_path / "a")
    assert len(first) >= access.MIN_TOKEN_LENGTH
    assert access.load_token(tmp_path / "a") == first
    assert access.load_token(tmp_path / "b") != first
    if sys.platform != "win32":
        assert (tmp_path / "a").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("weak", ["ctf-local-agent-token-9842", "short"])
def test_weak_configured_tokens_are_ignored(monkeypatch, tmp_path, weak):
    monkeypatch.setattr(settings, "LOCAL_AGENT_TOKEN", weak)
    assert access.load_token(tmp_path / "t") != weak


@pytest.mark.skipif(not main.FRONTEND_DIST.exists(), reason="needs a frontend build")
def test_page_server_stays_inside_the_build_folder(client):
    page = client.get("/").text
    for path in ("/..%2f..%2fREADME.md", "/%2e%2e/%2e%2e/README.md", "/..%5c..%5cREADME.md"):
        assert client.get(path).text == page
