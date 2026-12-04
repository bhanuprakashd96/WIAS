from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db
from app.browser_sessions.mitm_addon import GuardAddon
from app.browser_sessions.network_guard import GuardStore, NetworkGuard
from app.browser_sessions.proxy_policy import Capability, GuardRequest, ProxyDecision, ProxyPolicy


def _policy(mode: str = "agent") -> ProxyPolicy:
    return ProxyPolicy(
        session_id="session_1",
        mode=mode,
        fixture_origins=("http://127.0.0.1:8765",),
        human_origins=("https://accounts.google.com", "https://payments.example.com"),
        capabilities=(
            Capability(
                id="cap_1",
                method="POST",
                origin="https://bookmyshow.com",
                path="/api/hold",
                body_hash="abc",
                expires_at="2099-01-01T00:00:00+00:00",
            ),
        ),
    )


def test_public_read_is_allowed_and_private_destinations_are_denied() -> None:
    policy = _policy()

    assert policy.evaluate(GuardRequest(method="GET", url="https://bookmyshow.com/movies")).allowed is True
    for url in ("http://127.0.0.1:8000/health", "http://169.254.169.254/latest", "http://10.0.0.1/admin"):
        assert policy.evaluate(GuardRequest(method="GET", url=url)).allowed is False


def test_exact_fixture_loopback_origin_is_allowed() -> None:
    policy = _policy()

    decision = policy.evaluate(GuardRequest(method="GET", url="http://127.0.0.1:8765/movies"))

    assert decision.allowed is True
    assert policy.evaluate(GuardRequest(method="GET", url="http://127.0.0.1:8766/movies")).allowed is False


def test_fixture_mutations_allowed_in_agent_mode() -> None:
    policy = ProxyPolicy(
        session_id="session_1",
        mode="agent",
        fixture_origins=("http://127.0.0.1:8765",),
    )

    decision = policy.evaluate(GuardRequest(method="POST", url="http://127.0.0.1:8765/api/hold"))

    assert decision.allowed is True


def test_agent_mutations_allowed_without_capability() -> None:
    policy = _policy()

    decision = policy.evaluate(
        GuardRequest(method="POST", url="https://bookmyshow.com/api/hold", body=b"payload")
    )

    assert decision.allowed is True
    assert decision.reason == "agent_mutation_allowed"


def test_task_scoped_browser_writes_require_target_origin_and_block_sensitive_data(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.browser_sessions.proxy_policy.socket.getaddrinfo",
        lambda *_args, **_kwargs: [(None, None, None, None, ("8.8.8.8", 443))],
    )
    policy = ProxyPolicy(
        session_id="browser_write_1",
        mode="agent_write",
        human_origins=("https://example.com",),
    )

    assert policy.evaluate(GuardRequest(method="POST", url="https://example.com/api/preferences", body=b"theme=dark")).allowed is True
    assert policy.evaluate(GuardRequest(method="POST", url="https://other.example/api/preferences", body=b"theme=dark")).allowed is False
    assert policy.evaluate(GuardRequest(method="POST", url="https://example.com/api/login", body=b"user=a&password=b")).allowed is False
    assert policy.evaluate(GuardRequest(method="POST", url="https://example.com/api/update", body=b"password=secret")).allowed is False
    assert policy.evaluate(GuardRequest(method="POST", url="https://example.com/api/update?access_token=secret", body=b"theme=dark")).allowed is False


def test_task_readonly_browser_policy_blocks_public_mutations(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.browser_sessions.proxy_policy.socket.getaddrinfo",
        lambda *_args, **_kwargs: [(None, None, None, None, ("8.8.8.8", 443))],
    )
    policy = ProxyPolicy(session_id="browser_read_1", mode="agent_readonly")

    assert policy.evaluate(GuardRequest(method="GET", url="https://example.com/page")).allowed is True
    assert policy.evaluate(GuardRequest(method="POST", url="https://example.com/api/submit", body=b"value=1")).allowed is False


def test_websocket_writes_fail_closed() -> None:
    policy = _policy()

    assert policy.evaluate(GuardRequest(method="POST", url="https://bookmyshow.com/graphql")).allowed is True
    assert policy.evaluate(GuardRequest(method="POST", url="https://bookmyshow.com/beacon")).allowed is True
    assert policy.evaluate(GuardRequest(method="GET", url="wss://bookmyshow.com/socket", websocket=True)).allowed is False


def test_human_mode_allows_only_approved_auth_and_payment_origins() -> None:
    policy = _policy("human")

    assert policy.evaluate(GuardRequest(method="POST", url="https://accounts.google.com/login")).allowed is True
    assert policy.evaluate(GuardRequest(method="POST", url="https://payments.example.com/charge")).allowed is True
    assert policy.evaluate(GuardRequest(method="POST", url="https://bookmyshow.com/api/hold")).allowed is False


def test_unknown_methods_are_denied() -> None:
    decision = _policy().evaluate(GuardRequest(method="BREW", url="https://bookmyshow.com/"))

    assert isinstance(decision, ProxyDecision)
    assert decision.allowed is False


@pytest.fixture
def guard_store(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'guard.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    return GuardStore()


def test_capability_is_single_use(guard_store) -> None:
    guard_store.put_policy(_policy())
    guard_store.put_capability("session_1", _policy().capabilities[0])

    first = guard_store.consume("cap_1")
    second = guard_store.consume("cap_1")

    assert first is True
    assert second is False


def test_network_guard_launches_loopback_mitmproxy(tmp_path, monkeypatch) -> None:
    process = type("Process", (), {"pid": 1, "poll": lambda self: None, "terminate": lambda self: None, "wait": lambda self, timeout=None: 0})()
    commands = []

    def factory(args, **kwargs):
        commands.append((args, kwargs))
        return process

    monkeypatch.setattr("app.browser_sessions.network_guard.shutil.which", lambda _name: "/venv/bin/mitmdump")
    monkeypatch.setattr("app.browser_sessions.network_guard._free_port", lambda: 18080)
    guard = NetworkGuard(process_factory=factory, conf_root=tmp_path, wait_for_ready=False)

    handle = guard.start("session_1", _policy())

    assert handle.http_url == "http://127.0.0.1:18080"
    assert "--listen-host" in commands[0][0]
    assert "127.0.0.1" in commands[0][0]
    guard.stop(handle)


def test_addon_blocks_websocket_handshake(guard_store, monkeypatch) -> None:
    guard_store.put_policy(_policy())
    monkeypatch.setenv("WIS_GUARD_SESSION_ID", "session_1")
    flow = SimpleNamespace(
        request=SimpleNamespace(
            method="GET",
            pretty_url="wss://bookmyshow.com/socket",
            content=b"",
            headers={},
        ),
        websocket=object(),
        response=None,
    )

    GuardAddon().request(flow)

    assert flow.response is not None
    assert flow.response.status_code == 403
