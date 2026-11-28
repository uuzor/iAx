import pytest

from pas_common.manifest import (
    ManifestEntry,
    build_manifest,
    manifest_is_complete,
    sha256_bytes,
)


def test_build_manifest():
    m = build_manifest(
        "job-1", [ManifestEntry("pas/u/reports/job-1/report.pdf", "ab12", 99)]
    )
    assert m["job_id"] == "job-1"
    assert m["files"][0]["sha256"] == "ab12"
    assert manifest_is_complete(m)


def test_empty_manifest_rejected():
    with pytest.raises(ValueError):
        build_manifest("job-1", [])


@pytest.mark.parametrize("bad", [None, {}, {"files": []}, {"files": "x"}])
def test_incomplete_manifests(bad):
    assert not manifest_is_complete(bad)


def test_sha256_stable():
    assert sha256_bytes(b"abc") == sha256_bytes(b"abc")
    assert sha256_bytes(b"abc") != sha256_bytes(b"abd")
