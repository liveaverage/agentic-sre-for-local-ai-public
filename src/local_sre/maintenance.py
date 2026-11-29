"""Exclusive host maintenance authority, shared with the live controller lock."""

from contextlib import contextmanager
import fcntl
import json
import os
import sqlite3


@contextmanager
def provision_guard(settings, runtime):
    settings.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = (settings.state_dir / "controller.lock").open("a")
    marker = settings.state_dir / "provision-inflight"
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Stop the live booth controller before provisioning.") from None
        if marker.exists() or any(not runtime.safe_to_reset(f"lane-{n}") for n in range(1, 4)):
            raise RuntimeError("Prior application/provisioning work requires host reconciliation.")
        path = settings.state_dir / "control.sqlite3"
        if path.exists():
            with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
                state = json.loads(db.execute("SELECT body FROM state WHERE id=1").fetchone()[0])
            if any(
                lane.get("active") or lane.get("transition_inflight") or lane.get("reconciliation_required")
                for lane in state["lanes"].values()
            ) or any(job["status"] in {"running", "repairing", "unknown"} for job in state["jobs"].values()):
                raise RuntimeError(
                    "Drain and reconcile prior participants, agent runs and transitions before provisioning."
                )
        descriptor = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(str(os.getpid()))
            file.flush()
            os.fsync(file.fileno())
        yield
        marker.unlink()
    finally:
        lock.close()
