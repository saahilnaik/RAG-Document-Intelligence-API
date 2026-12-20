from pathlib import Path

from langchain_community.document_loaders import Docx2txtLoader, PyPDFLoader, TextLoader
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from core.config import get_settings


class DocumentTooLargeError(ValueError):
    pass


def extract_text(path: str, file_type: str) -> list[Document]:
    """Load a file into page Documents, stopping once the text exceeds
    MAX_EXTRACTED_CHARS (guards against decompression bombs and documents too
    large to embed in reasonable time). PDFs are read page by page."""
    if file_type == ".pdf":
        loader = PyPDFLoader(path)
    elif file_type == ".docx":
        loader = Docx2txtLoader(path)
    elif file_type in {".txt", ".md"}:
        loader = TextLoader(path, encoding="utf-8")
    else:
        raise ValueError(f"Unsupported file type: {file_type}")

    limit = get_settings().MAX_EXTRACTED_CHARS
    docs: list[Document] = []
    total = 0
    for doc in loader.lazy_load():
        total += len(doc.page_content)
        if total > limit:
            raise DocumentTooLargeError(f"Extracted text exceeds {limit} characters")
        docs.append(doc)
    return docs


def chunk_documents(docs: list[Document], doc_id: str, filename: str) -> list[Document]:
    settings = get_settings()
    file_type = Path(filename).suffix.lower()

    for doc in docs:
        doc.metadata["doc_id"] = str(doc_id)
        doc.metadata["filename"] = filename
        doc.metadata["file_type"] = file_type
        
        # Handle page_number: use 'page' key if available (PDFs), otherwise default to 1
        if "page" in doc.metadata:
            doc.metadata["page_number"] = doc.metadata.pop("page") + 1
        else:
            # Ensure page_number is always set for non-PDF documents or PDFs without page metadata
            doc.metadata["page_number"] = doc.metadata.get("page_number", 1)

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.CHUNK_SIZE,
        chunk_overlap=settings.CHUNK_OVERLAP,
    )
    chunks = splitter.split_documents(docs)
    
    # Ensure all chunks have required metadata fields
    for chunk in chunks:
        chunk.metadata.setdefault("doc_id", str(doc_id))
        chunk.metadata.setdefault("filename", filename)
        chunk.metadata.setdefault("file_type", file_type)
        chunk.metadata.setdefault("page_number", 1)
    
    return chunks
