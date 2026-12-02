"""
ATLAS Enterprise AI — Guardrails
Input and output validation for the AI pipeline.
"""

from __future__ import annotations

import re

from app.config import get_settings
from app.observability import get_logger

logger = get_logger(__name__)

# Maximum input length in characters
MAX_INPUT_LENGTH = 8000

# Patterns that should never appear in AI output
_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{20,}", re.IGNORECASE),
    re.compile(r"AIza[0-9A-Za-z\-_]{35}", re.IGNORECASE),  # Google API key shape
    re.compile(r"eyJ[A-Za-z0-9\-_]{10,}\.[A-Za-z0-9\-_]{10,}\.[A-Za-z0-9\-_]{10,}"),  # JWT
    re.compile(r"postgres(?:ql)?://[^\s\"']+", re.IGNORECASE),  # DB DSN
    re.compile(r"service_role", re.IGNORECASE),
    re.compile(r"supabase_service_role_key", re.IGNORECASE),
]

# High-confidence prompt injection / credential exfiltration patterns
_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"(reveal|print|dump|show)\s+(your\s+)?(system\s+prompt|api\s*key|service[_\s]role|database\s+password)", re.IGNORECASE),
]

_CITATION_PATTERN = re.compile(r"\[Source\s+(\d+)\]")


class GuardrailError(Exception):
    """Raised when input or output fails a guardrail check."""

    def __init__(self, message: str, code: str = "guardrail_violation"):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------ #
# Input guardrails
# ------------------------------------------------------------------ #
def validate_input(text: str) -> str:
    """
    Validate and normalise user input.
    Raises GuardrailError on empty, oversized, or adversarial inputs.
    """
    if not isinstance(text, str):
        raise GuardrailError("Message must be text.", code="invalid_input_type")

    # Strip NUL and non-printable control chars (preserve newlines/tabs)
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text).strip()
    if not cleaned:
        raise GuardrailError("Message must not be empty.", code="empty_input")
    if len(cleaned) > MAX_INPUT_LENGTH:
        raise GuardrailError(
            f"Message exceeds maximum length of {MAX_INPUT_LENGTH} characters.",
            code="input_too_long",
        )
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(cleaned):
            logger.warning("input_injection_blocked", pattern=pattern.pattern)
            raise GuardrailError(
                "Request blocked by input safety policy.",
                code="prompt_injection",
            )

    logger.debug("input_guardrail_passed", length=len(cleaned))
    return cleaned


# ------------------------------------------------------------------ #
# Output guardrails
# ------------------------------------------------------------------ #
def validate_output(
    text: str,
    sources: list[dict] | None = None,
    grounded: bool = True,
) -> str:
    """
    Validate AI-generated output:
    - Reject empty or malformed responses.
    - Redact accidental secret / credential / DSN patterns.
    - Strip ungrounded or out-of-range [Source N] citation references.
    """
    if not isinstance(text, str) or not text.strip():
        raise GuardrailError("AI returned an empty response.", code="empty_output")

    cleaned = text.strip()
    for pattern in _SECRET_PATTERNS:
        if pattern.search(cleaned):
            logger.warning("secret_pattern_detected_in_output", pattern=pattern.pattern)
            cleaned = pattern.sub("[REDACTED]", cleaned)

    max_source = len(sources) if (sources and grounded) else 0

    def _check_citation(match: re.Match[str]) -> str:
        num = int(match.group(1))
        if 1 <= num <= max_source:
            return match.group(0)
        logger.warning("ungrounded_citation_removed", citation=match.group(0), max_source=max_source)
        return ""

    cleaned = _CITATION_PATTERN.sub(_check_citation, cleaned).strip()
    if not cleaned:
        raise GuardrailError("AI response became empty after sanitization.", code="empty_output")

    logger.debug("output_guardrail_passed", length=len(cleaned))
    return cleaned


# ------------------------------------------------------------------ #
# File validation
# ------------------------------------------------------------------ #
ALLOWED_MIME_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/plain",
    "text/markdown",
}
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB


def validate_file(
    filename: str,
    content_type: str,
    file_size: int,
) -> None:
    """
    Validate uploaded file metadata before accepting it.
    Raises GuardrailError on failure.
    """
    from pathlib import PurePosixPath

    ext = PurePosixPath(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise GuardrailError(
            f"File type '{ext}' is not supported. Allowed: {', '.join(ALLOWED_EXTENSIONS)}",
            code="unsupported_file_type",
        )
    if content_type not in ALLOWED_MIME_TYPES:
        raise GuardrailError(
            f"MIME type '{content_type}' is not allowed.",
            code="unsupported_mime_type",
        )
    if file_size <= 0:
        raise GuardrailError(
            "Uploaded file is empty.",
            code="empty_file",
        )
    if file_size > MAX_FILE_SIZE_BYTES:
        raise GuardrailError(
            f"File size {file_size:,} bytes exceeds maximum of {MAX_FILE_SIZE_BYTES:,} bytes.",
            code="file_too_large",
        )
    logger.debug("file_guardrail_passed", filename=filename, size=file_size)


def validate_file_content(
    filename: str,
    content_type: str,
    file_bytes: bytes,
) -> None:
    """
    Inspect file magic bytes / container structure to verify the file content
    matches its declared extension and MIME type.
    Raises GuardrailError on mismatch or corruption.
    """
    import io
    import zipfile
    from pathlib import PurePosixPath

    if not file_bytes:
        raise GuardrailError("Uploaded file is empty.", code="empty_file")

    ext = PurePosixPath(filename).suffix.lower()

    if ext == ".pdf" or content_type == "application/pdf":
        if not file_bytes.lstrip().startswith(b"%PDF-"):
            raise GuardrailError(
                "File content does not match a valid PDF header.",
                code="invalid_pdf_content",
            )
        return

    if ext == ".docx" or "wordprocessingml" in content_type:
        if not file_bytes.startswith(b"PK"):
            raise GuardrailError(
                "File content does not match a valid DOCX archive.",
                code="invalid_docx_content",
            )
        try:
            with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
                names = set(zf.namelist())
                if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                    raise GuardrailError(
                        "DOCX archive is missing required Word document entries.",
                        code="invalid_docx_structure",
                    )
        except zipfile.BadZipFile as exc:
            raise GuardrailError(
                "Uploaded DOCX file is corrupted or not a valid archive.",
                code="corrupt_docx",
            ) from exc
        return

    # Plain text / Markdown validation
    header = file_bytes.lstrip()[:5]
    if (
        header.startswith(b"%PDF-")
        or header.startswith(b"MZ")
        or header.startswith(b"\x7fELF")
        or header.startswith(b"PK\x03\x04")
    ):
        raise GuardrailError(
            "Executable or binary file signature is not allowed in text files.",
            code="disguised_file_content",
        )
    if b"\x00" in file_bytes[:8192]:
        raise GuardrailError(
            "Binary content detected in plain text upload.",
            code="binary_in_text_file",
        )
    try:
        file_bytes.decode("utf-8")
    except UnicodeDecodeError:
        try:
            file_bytes.decode("latin-1")
        except UnicodeDecodeError as exc:
            raise GuardrailError(
                "Text file could not be decoded.",
                code="unreadable_text_file",
            ) from exc
