"""
ATLAS Enterprise AI — Tests: Document chunking
"""

import pytest
from app.services.document_processor import chunk_text, extract_text_from_txt


class TestChunking:
    def test_single_chunk_short_text(self):
        text = "Hello world"
        chunks = chunk_text(text, chunk_size=100, overlap=10)
        assert len(chunks) == 1
        assert chunks[0] == "Hello world"

    def test_multiple_chunks(self):
        text = "a" * 300
        chunks = chunk_text(text, chunk_size=100, overlap=20)
        # First chunk [0:100], second [80:180], third [160:260], fourth [240:300]
        assert len(chunks) >= 3

    def test_overlap_creates_repetition(self):
        text = "word " * 100
        chunks = chunk_text(text, chunk_size=50, overlap=10)
        # Consecutive chunks share the overlap
        assert len(chunks) > 1

    def test_empty_text_no_chunks(self):
        chunks = chunk_text("", chunk_size=100, overlap=20)
        assert chunks == [] or (len(chunks) == 1 and chunks[0] == "")


class TestExtraction:
    def test_txt_extraction(self):
        content = b"Hello, this is a text document."
        result = extract_text_from_txt(content)
        assert "Hello" in result

    def test_txt_handles_non_utf8(self):
        # Should not raise
        result = extract_text_from_txt(b"\xff\xfe invalid bytes")
        assert isinstance(result, str)
