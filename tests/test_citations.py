import pytest
from langchain_core.documents import Document

from services.citations import find_unverified_citations, normalize_brackets

DOCS = [Document(page_content="x", metadata={"filename": "a.pdf", "page_number": 2})]


def test_normalize_brackets():
    assert normalize_brackets("\u3010a.pdf:2\u3011") == "[a.pdf:2]"


@pytest.mark.parametrize(
    "answer",
    ["\u3010a.pdf:2\u3011", "\u3010a.pdf:2\u2020L1-L9\u3011", "[source: a.pdf:2]", "[ a.pdf:2 ]"],
)
def test_real_citation_variants_are_verified(answer):
    assert find_unverified_citations(answer, DOCS) == []


@pytest.mark.parametrize("answer", ["\u3010b.pdf:1\u3011", "[source: b.pdf:1]", "[a.pdf:9]"])
def test_invented_citation_variants_are_reported(answer):
    assert len(find_unverified_citations(answer, DOCS)) == 1
