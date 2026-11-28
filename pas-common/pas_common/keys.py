"""S3 key layout builder. Keys are immutable once written (v1 §2.3)."""

import re

_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _check(label: str, value: str) -> str:
    if not value or not _SAFE.match(value) or ".." in value or "/" in value:
        raise ValueError(f"unsafe {label}: {value!r}")
    return value


def report_dir(user_id: str, job_id: str) -> str:
    return f"pas/{_check('user_id', user_id)}/reports/{_check('job_id', job_id)}"


def report_key(user_id: str, job_id: str, filename: str) -> str:
    name = _check("filename", filename)
    if "/" in name:
        raise ValueError(f"unsafe filename: {filename!r}")
    return f"{report_dir(user_id, job_id)}/{name}"


def manifest_key(user_id: str, job_id: str) -> str:
    return report_key(user_id, job_id, "manifest.json")


def document_dir(user_id: str, doc_id: str) -> str:
    return f"pas/{_check('user_id', user_id)}/documents/{_check('doc_id', doc_id)}"


def document_key(user_id: str, doc_id: str, filename: str) -> str:
    return f"{document_dir(user_id, doc_id)}/{_check('filename', filename)}"


def export_key(user_id: str, export_id: str, filename: str) -> str:
    return (
        f"pas/{_check('user_id', user_id)}/exports/"
        f"{_check('export_id', export_id)}/{_check('filename', filename)}"
    )


def backup_key(user_id: str, filename: str) -> str:
    return f"pas/{_check('user_id', user_id)}/backups/{_check('filename', filename)}"
