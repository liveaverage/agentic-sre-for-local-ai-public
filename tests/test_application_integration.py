"""Opt-in checks against the isolated, real application stack, never a fixture."""

import os
import time

import pytest

from local_sre.runtime import create_runtime
from local_sre.settings import Settings

pytestmark = pytest.mark.skipif(
    os.environ.get("SRE_REAL_STACK") != "1", reason="Requires the prepared isolated application stack"
)


@pytest.fixture
async def runtime():
    instance = create_runtime(Settings.environment())
    try:
        yield instance
    finally:
        if hasattr(instance, "close"):
            await instance.close()


@pytest.mark.parametrize(
    "fault,repair",
    [
        ("database_address", "restore_database_address"),
        ("proxy_port", "restore_proxy_port"),
        ("database_stopped", "start_database"),
    ],
)
async def test_original_procedure_really_fails_and_recovers_without_data_loss(fault, repair, runtime):
    await runtime.reset("lane-1")
    assert (await runtime.verify("lane-1"))["ok"] is True
    await runtime.inject("lane-1", [fault])
    broken = await runtime.verify("lane-1")
    assert broken["ok"] is False
    evidence = await runtime.inspect("lane-1")
    if fault == "database_address":
        assert evidence["wiki_db_host"] == "db-old"
        assert evidence["db_ready"] is True
    elif fault == "proxy_port":
        assert evidence["proxy_upstream_port"] == 3001
    else:
        assert evidence["db_ready"] is False
    started = time.monotonic()
    await runtime.repair("lane-1", repair)
    for _ in range(20):
        recovered = await runtime.verify("lane-1")
        if recovered["ok"]:
            break
        import asyncio

        await asyncio.sleep(0.5)
    assert recovered == {
        "ok": True,
        "http_status": 200,
        "page_id": "network-equipment-maintenance",
        "content_verified": True,
        "database_authenticated": True,
    }
    print(
        f"{fault}: application repair and verification {time.monotonic() - started:.2f}s (no model included)"
    )


async def test_combined_repairs_are_independent_and_only_original_content_proves_recovery(runtime):
    import asyncio

    await runtime.reset("lane-1")
    await runtime.inject("lane-1", ["database_address", "proxy_port", "database_stopped"])
    for action in ["start_database", "restore_database_address"]:
        await runtime.repair("lane-1", action)
        assert (await runtime.verify("lane-1"))["ok"] is False
    await runtime.repair("lane-1", "restore_proxy_port")
    for _ in range(30):
        result = await runtime.verify("lane-1")
        if result["ok"]:
            break
        await asyncio.sleep(0.5)
    assert result["content_verified"] is True and result["database_authenticated"] is True
