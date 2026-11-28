import pytest
from pydantic import ValidationError

from pas_common.schemas import ExtractedRecord, JobSubmitRequest


def test_extracted_record_valid():
    rec = ExtractedRecord.model_validate(
        {
            "title": "Ada Grant",
            "sponsor": "Ada Fund",
            "deadline": "2027-03-01",
            "eligibility": {"gpa": ">=3.0"},
            "amount": "$5,000",
            "quote": "Applications close March 1, 2027.",
        }
    )
    assert rec.title == "Ada Grant"


def test_extracted_record_quote_required():
    with pytest.raises(ValidationError):
        ExtractedRecord.model_validate({"title": "Ada Grant", "quote": ""})


def test_job_submit_rejects_empty_question():
    with pytest.raises(ValidationError):
        JobSubmitRequest.model_validate({"question": ""})
