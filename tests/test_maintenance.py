import fcntl

import pytest

from local_sre.maintenance import provision_guard
from local_sre.runtime import DockerRuntime
from local_sre.settings import Settings
from local_sre.store import Store


def test_provisioning_cannot_enter_while_controller_owns_the_environment(tmp_path):
    settings = Settings(state_dir=tmp_path)
    runtime = DockerRuntime(settings)
    with (tmp_path / "controller.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(RuntimeError, match="Stop the live booth"):
            with provision_guard(settings, runtime):
                pytest.fail("Privileged provisioning must not begin")
    assert not (tmp_path / "provision-inflight").exists()


def test_interrupted_provisioning_remains_quarantined_across_new_processes(tmp_path):
    settings = Settings(state_dir=tmp_path)
    with pytest.raises(RuntimeError, match="interrupted"):
        with provision_guard(settings, DockerRuntime(settings)):
            raise RuntimeError("interrupted")
    assert (tmp_path / "provision-inflight").exists()
    with pytest.raises(RuntimeError, match="requires host reconciliation"):
        with provision_guard(settings, DockerRuntime(settings)):
            pytest.fail("An interrupted provision must not be retried blindly")


@pytest.mark.parametrize("pending", ["adapter", "participant", "agent"])
def test_provisioning_preserves_prior_application_authority_and_uncertainty(tmp_path, pending):
    settings = Settings(state_dir=tmp_path)
    runtime = DockerRuntime(settings)
    runtime.prepare("lane-1")
    before = (tmp_path / "lane-1/compose.env").read_bytes()
    if pending == "adapter":
        (tmp_path / "lane-1/operation-inflight").touch()
    else:
        Store(
            tmp_path / "control.sqlite3",
            {
                "lanes": {"lane-1": {"active": "person" if pending == "participant" else None}},
                "jobs": {"job": {"status": "unknown"}} if pending == "agent" else {},
            },
        )
    with pytest.raises(RuntimeError):
        with provision_guard(settings, runtime):
            pytest.fail("Unreconciled application work must block provisioning")
    assert before == (tmp_path / "lane-1/compose.env").read_bytes()
    assert not (tmp_path / "provision-inflight").exists()
