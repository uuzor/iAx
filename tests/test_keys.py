import pytest

from pas_common import keys


def test_report_key_layout():
    assert (
        keys.report_key("u1", "job-abc", "report.pdf")
        == "pas/u1/reports/job-abc/report.pdf"
    )


def test_manifest_key():
    assert (
        keys.manifest_key("u1", "job-abc")
        == "pas/u1/reports/job-abc/manifest.json"
    )


def test_document_export_backup_keys():
    assert (
        keys.document_key("u1", "d1", "original.pdf")
        == "pas/u1/documents/d1/original.pdf"
    )
    assert (
        keys.export_key("u1", "e1", "output.xlsx")
        == "pas/u1/exports/e1/output.xlsx"
    )
    assert (
        keys.backup_key("u1", "state-20261128.db")
        == "pas/u1/backups/state-20261128.db"
    )


@pytest.mark.parametrize("bad", ["", "../x", "a/b", ".."])
def test_unsafe_segments_rejected(bad):
    with pytest.raises(ValueError):
        keys.report_key("u1", "job-abc", bad)
    with pytest.raises(ValueError):
        keys.report_key(bad, "job-abc", "r.pdf")
