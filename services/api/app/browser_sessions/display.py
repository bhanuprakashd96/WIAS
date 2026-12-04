from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True, slots=True)
class DisplayHandle:
    number: int
    process: Any
    reservation_path: Path | None = None

    @property
    def name(self) -> str:
        return f":{self.number}"


class DisplayManager:
    def __init__(
        self,
        process_factory: Callable[..., Any] | None = None,
        socket_dir: Path | None = None,
    ) -> None:
        self.process_factory = process_factory or subprocess.Popen
        self.socket_dir = socket_dir or Path("/tmp/.X11-unix")

    def _display_in_use(self, number: int) -> bool:
        return (self.socket_dir / f"X{number}").exists() or Path(f"/tmp/.X{number}-lock").exists()

    def _reserve_display(self) -> tuple[int, Path]:
        for number in range(90, 200):
            if self._display_in_use(number):
                continue
            reservation = self.socket_dir / f".wis-display-{number}.lock"
            try:
                descriptor = os.open(reservation, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                continue
            os.close(descriptor)
            return number, reservation
        raise RuntimeError("no free Xvfb display")

    def _wait_for_socket(self, number: int, timeout: float = 10.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (self.socket_dir / f"X{number}").exists():
                return True
            time.sleep(0.05)
        return False

    def start(self) -> DisplayHandle:
        executable = shutil.which("Xvfb")
        if not executable:
            raise RuntimeError("xvfb_unavailable")
        number, reservation = self._reserve_display()
        process = self.process_factory(
            [executable, f":{number}", "-screen", "0", "1440x900x24", "-nolisten", "tcp"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        if not self._wait_for_socket(number):
            process.terminate()
            reservation.unlink(missing_ok=True)
            raise RuntimeError("xvfb_start_timeout")
        return DisplayHandle(number=number, process=process, reservation_path=reservation)

    def stop(self, handle: DisplayHandle) -> None:
        process = handle.process
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        if handle.reservation_path:
            handle.reservation_path.unlink(missing_ok=True)
