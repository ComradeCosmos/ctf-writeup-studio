import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.websockets import WebSocketDisconnect

from app import main
from app.core import access
from app.core.config import settings
from app.core.database import Base, get_db
from app.services.local_runner import LocalRunnerService

TOKEN = "test-token-" + "x" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
RUN_LOCAL = "/api/v1/sessions/run-local"
HISTORY = "/api/v1/sessions/real-shell-history"
COMMAND = {"session_id": "S", "challenge_id": "C", "command": "echo hi"}


@pytest.fixture
def calls(monkeypatch):
    """Records what would have been run. Nothing is executed."""
    made = []

    def execute(command, **kwargs):
        made.append(command)
        return {"stdout": "hi", "stderr": "", "exit_code": 0, "duration_ms": 1, "cwd": "", "sha256_hash": "0" * 64}

    monkeypatch.setattr(LocalRunnerService, "execute_command", staticmethod(execute))
    monkeypatch.setattr(LocalRunnerService, "get_real_host_history", staticmethod(lambda limit=50: []))
    return made


@pytest.fixture
def client(monkeypatch, calls):
    monkeypatch.setattr(settings, "LOCAL_AGENT_TOKEN", TOKEN)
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


@pytest.mark.parametrize("headers", [
    {}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "}, {"Authorization": TOKEN},
    {"Authorization": "Bearer ctf-local-agent-token-9842"},
])
def test_commands_and_history_need_the_token(client, calls, headers):
    assert client.post(RUN_LOCAL, json=COMMAND, headers=headers).status_code == 401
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
    upload = client.post("/api/v1/evidence/upload", files={"file": ("a.txt", b"a")}, headers=headers)
    assert upload.status_code == 403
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
