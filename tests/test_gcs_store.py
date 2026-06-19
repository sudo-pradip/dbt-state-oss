"""Integration tests for GCSStore, run against a local GCS-compatible endpoint.

These exercise the real google-cloud-storage path. They reach the endpoint named
by the standard ``STORAGE_EMULATOR_HOST`` env var (the client reads it natively) -
the store itself has no knowledge of any emulator. If no endpoint is configured,
or it is unreachable, the whole module is skipped so the suite stays green.

To run them, point STORAGE_EMULATOR_HOST at a local GCS-compatible server, e.g.:

    docker run -d -p 4588:4588 floci/floci-gcp:latest
    STORAGE_EMULATOR_HOST=http://localhost:4588 GOOGLE_CLOUD_PROJECT=floci-local \
    pytest tests/test_gcs_store.py
"""
from __future__ import annotations

import os
import socket
import urllib.parse

import pytest

from dbt_state_oss.store import ExecutionRecord, GCSStore

_ENDPOINT = os.environ.get("STORAGE_EMULATOR_HOST")


def _endpoint_reachable(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(
    not _ENDPOINT or not _endpoint_reachable(_ENDPOINT),
    reason="no reachable GCS endpoint (set STORAGE_EMULATOR_HOST to a running GCS-compatible server)",
)


def _record(target: str, fingerprint: str, **kw) -> ExecutionRecord:
    return ExecutionRecord(
        target_table=target,
        fingerprint=fingerprint,
        execution_type=kw.pop("execution_type", "table"),
        **kw,
    )


@pytest.fixture
def store():
    # A unique bucket per test run keeps repeated runs from contending.
    bucket = "dbtstate-test-" + os.urandom(6).hex()
    return GCSStore(bucket=bucket, prefix="state/")


def test_bucket_is_created_and_empty_target_returns_nothing(store):
    assert store.get_records("prod.never_seen") == []


def test_add_then_get_round_trips_a_record(store):
    rec = _record("prod.fct_orders", "fp1", last_modified_epoch=1700000000)
    store.add_record(rec)

    got = store.get_records("prod.fct_orders")

    assert got == [rec]


def test_multiple_records_for_one_target_are_all_returned(store):
    r1 = _record("prod.fct_orders", "fp1", created_at=1.0)
    r2 = _record("prod.fct_orders", "fp2", created_at=2.0)
    store.add_record(r1)
    store.add_record(r2)

    got = store.get_records("prod.fct_orders")

    assert sorted(g.fingerprint for g in got) == ["fp1", "fp2"]


def test_targets_are_isolated_from_each_other(store):
    store.add_record(_record("prod.model_a", "fpa"))
    store.add_record(_record("prod.model_b", "fpb"))

    a = store.get_records("prod.model_a")
    b = store.get_records("prod.model_b")

    assert [r.fingerprint for r in a] == ["fpa"]
    assert [r.fingerprint for r in b] == ["fpb"]


def test_identical_record_written_twice_is_idempotent(store):
    rec = _record("prod.fct_orders", "fp1", created_at=5.0)
    store.add_record(rec)
    store.add_record(rec)

    got = store.get_records("prod.fct_orders")

    assert got == [rec]
