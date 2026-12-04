from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select, update

from app import db
from app.browser_sessions.proxy_policy import Capability, GuardRequest, ProxyPolicy


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass(frozen=True, slots=True)
class ProxyHandle:
    session_id: str
    http_url: str
    process: Any
    policy_name: str
    conf_dir: Path


class GuardStore:
    def put_policy(self, policy: ProxyPolicy) -> None:
        with db.SessionLocal() as session:
            row = session.get(db.BrowserGuardPolicyRow, policy.session_id)
            values = {
                "mode": policy.mode,
                "fixture_origins_json": json.dumps(policy.fixture_origins),
                "human_origins_json": json.dumps(policy.human_origins),
                "updated_at": _now(),
            }
            if row:
                for key, value in values.items():
                    setattr(row, key, value)
            else:
                session.add(db.BrowserGuardPolicyRow(session_id=policy.session_id, **values))
            session.commit()

    def get_policy(self, session_id: str) -> ProxyPolicy | None:
        with db.SessionLocal() as session:
            row = session.get(db.BrowserGuardPolicyRow, session_id)
            if not row:
                return None
            capabilities = session.scalars(
                select(db.BrowserGuardCapabilityRow).where(
                    db.BrowserGuardCapabilityRow.session_id == session_id,
                    db.BrowserGuardCapabilityRow.consumed_at.is_(None),
                )
            )
            return ProxyPolicy(
                session_id=session_id,
                mode=row.mode,
                fixture_origins=tuple(json.loads(row.fixture_origins_json)),
                human_origins=tuple(json.loads(row.human_origins_json)),
                capabilities=tuple(
                    Capability(
                        id=item.id,
                        method=item.method,
                        origin=item.origin,
                        path=item.path,
                        body_hash=item.body_hash,
                        expires_at=item.expires_at,
                    )
                    for item in capabilities
                ),
            )

    def put_capability(self, session_id: str, capability: Capability) -> None:
        with db.SessionLocal() as session:
            session.add(
                db.BrowserGuardCapabilityRow(
                    id=capability.id,
                    session_id=session_id,
                    method=capability.method,
                    origin=capability.origin,
                    path=capability.path,
                    body_hash=capability.body_hash,
                    expires_at=capability.expires_at,
                )
            )
            session.commit()

    def consume(self, capability_id: str) -> bool:
        with db.SessionLocal() as session:
            result = session.execute(
                update(db.BrowserGuardCapabilityRow)
                .where(db.BrowserGuardCapabilityRow.id == capability_id, db.BrowserGuardCapabilityRow.consumed_at.is_(None))
                .values(consumed_at=_now())
            )
            session.commit()
            return result.rowcount == 1


class NetworkGuard:
    def __init__(
        self,
        process_factory: Callable[..., Any] | None = None,
        conf_root: str | Path | None = None,
        wait_for_ready: bool = True,
    ) -> None:
        self.process_factory = process_factory or subprocess.Popen
        self.conf_root = Path(conf_root or "./data/browser_guard")
        self.wait_for_ready = wait_for_ready

    def _mitmdump(self) -> str:
        configured = shutil.which("mitmdump")
        if configured:
            return configured
        sibling = Path(sys.executable).with_name("mitmdump")
        if sibling.is_file():
            return str(sibling)
        raise RuntimeError("mitmproxy_unavailable")

    def _wait_for_port(self, port: int, process: Any, timeout: float = 15.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("mitmproxy_exited_during_start")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("mitmproxy_start_timeout")

    def start(self, session_id: str, policy: ProxyPolicy) -> ProxyHandle:
        GuardStore().put_policy(policy)
        port = _free_port()
        conf_dir = self.conf_root / session_id
        conf_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(conf_dir, 0o700)
        service_root = Path(__file__).resolve().parents[2]
        env = dict(os.environ)
        env["WIS_GUARD_SESSION_ID"] = session_id
        env["PYTHONPATH"] = str(service_root)
        command = [
            self._mitmdump(),
            "--listen-host",
            "127.0.0.1",
            "--listen-port",
            str(port),
            "--set",
            f"confdir={conf_dir}",
            "--set",
            "connection_strategy=lazy",
            "-s",
            str(Path(__file__).with_name("mitm_addon.py").resolve()),
        ]
        process = self.process_factory(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            start_new_session=True,
        )
        if self.wait_for_ready:
            self._wait_for_port(port, process)
        return ProxyHandle(session_id, f"http://127.0.0.1:{port}", process, policy.mode, conf_dir)

    def stop(self, handle: ProxyHandle) -> None:
        if handle.process.poll() is not None:
            return
        handle.process.terminate()
        try:
            handle.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            handle.process.kill()
            handle.process.wait(timeout=5)
