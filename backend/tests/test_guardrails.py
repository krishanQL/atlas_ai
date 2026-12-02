"""
ATLAS Enterprise AI — Tests: Guardrails
"""

import pytest
from app.guardrails import (
    GuardrailError,
    validate_input,
    validate_output,
    validate_file,
    MAX_INPUT_LENGTH,
)


class TestInputGuardrail:
    def test_valid_input(self):
        result = validate_input("What is the refund policy?")
        assert result == "What is the refund policy?"

    def test_empty_input_raises(self):
        with pytest.raises(GuardrailError) as exc_info:
            validate_input("   ")
        assert exc_info.value.code == "empty_input"

    def test_too_long_raises(self):
        long_text = "a" * (MAX_INPUT_LENGTH + 1)
        with pytest.raises(GuardrailError) as exc_info:
            validate_input(long_text)
        assert exc_info.value.code == "input_too_long"

    def test_strips_whitespace(self):
        result = validate_input("  hello  ")
        assert result == "hello"


class TestOutputGuardrail:
    def test_valid_output(self):
        result = validate_output("The refund window is 30 days.")
        assert "30 days" in result

    def test_empty_output_raises(self):
        with pytest.raises(GuardrailError) as exc_info:
            validate_output("")
        assert exc_info.value.code == "empty_output"

    def test_redacts_google_api_key(self):
        text = "Here is the key: AIzaSyABC123XYZabc123XYZabc123XYZ1234567"
        result = validate_output(text)
        assert "AIza" not in result
        assert "[REDACTED]" in result


class TestFileGuardrail:
    def test_valid_pdf(self):
        validate_file("report.pdf", "application/pdf", 1024)

    def test_valid_docx(self):
        validate_file(
            "doc.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            2048,
        )

    def test_unsupported_extension(self):
        with pytest.raises(GuardrailError) as exc_info:
            validate_file("image.exe", "application/octet-stream", 100)
        assert exc_info.value.code == "unsupported_file_type"

    def test_file_too_large(self):
        with pytest.raises(GuardrailError) as exc_info:
            validate_file("big.pdf", "application/pdf", 100 * 1024 * 1024)
        assert exc_info.value.code == "file_too_large"
