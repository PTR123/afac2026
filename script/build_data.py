"""Build Chunked Data from Raw Documents"""

import json
import os
import re
from typing import Dict, List
import PyPDF2
import pdfplumber
from loguru import logger


def extract_text_from_pdf(pdf_path: str) -> str:
    """
    Extract text from PDF file.

    Args:
        pdf_path: Path to PDF file

    Returns:
        Extracted text content
    """
    text = ""

    try:
        # Try pdfplumber first (better for complex PDFs)
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text + "\n"

        logger.info(f"Extracted text from PDF: {pdf_path} ({len(text)} chars)")

    except Exception as e:
        logger.warning(f"pdfplumber failed: {e}, trying PyPDF2")

        # Fallback to PyPDF2
        try:
            with open(pdf_path, "rb") as f:
                pdf_reader = PyPDF2.PdfReader(f)
                for page in pdf_reader.pages:
                    page_text = page.extract_text()
                    if page_text:
                        text += page_text + "\n"

            logger.info(f"Extracted text with PyPDF2: {pdf_path} ({len(text)} chars)")

        except Exception as e:
            logger.error(f"PDF extraction failed: {e}")
            raise ValueError(f"Failed to extract PDF: {e}")

    return text


def extract_text_from_txt(txt_path: str) -> str:
    """
    Extract text from txt file.

    Args:
        txt_path: Path to txt file

    Returns:
        Text content
    """
    try:
        with open(txt_path, "r", encoding="utf-8") as f:
            text = f.read()

        logger.info(f"Loaded text file: {txt_path} ({len(text)} chars)")
        return text

    except Exception as e:
        logger.error(f"Failed to read txt: {e}")
        raise ValueError(f"Failed to read txt: {e}")


def clean_text(text: str) -> str:
    """
    Clean extracted text.

    Args:
        text: Raw text

    Returns:
        Cleaned text
    """
    # Remove excessive whitespace
    text = re.sub(r"\s+", " ", text)

    # Remove control characters
    text = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", text)

    # Normalize Chinese punctuation
    text = text.replace("，", ",").replace("。", ".")

    return text.strip()


def chunk_text(
    text: str,
    chunk_size: int = 500,
    overlap: int = 100
) -> List[Dict]:
    """
    Split text into chunks with overlap.

    Args:
        text: Text to chunk
        chunk_size: Chunk size in characters
        overlap: Overlap between chunks

    Returns:
        List of chunk dictionaries
    """
    chunks = []

    # Clean text first
    cleaned_text = clean_text(text)

    # Split with overlap
    start = 0
    chunk_id = 0

    while start < len(cleaned_text):
        end = start + chunk_size

        # Extract chunk
        chunk_content = cleaned_text[start:end]

        if len(chunk_content) < 50:  # Skip too short chunks
            break

        chunks.append({
            "chunk_id": f"chunk_{chunk_id}",
            "content": chunk_content,
            "start": start,
            "end": end
        })

        # Move to next chunk
        start = end - overlap
        chunk_id += 1

    logger.info(f"Created {len(chunks)} chunks (size={chunk_size}, overlap={overlap})")
    return chunks


def process_documents(
    raw_docs_dir: str,
    output_path: str,
    chunk_size: int = 500,
    overlap: int = 100
) -> None:
    """
    Process all documents in directory and save chunks.

    Args:
        raw_docs_dir: Directory with raw documents
        output_path: Path to output chunks.json
        chunk_size: Chunk size
        overlap: Overlap size
    """
    all_chunks = []

    # Iterate over all files (recursive)
    for root, dirs, files in os.walk(raw_docs_dir):
        for filename in files:
            file_path = os.path.join(root, filename)

            logger.info(f"Processing: {filename}")

            # Extract text based on file type (case-insensitive)
            filename_lower = filename.lower()
            if filename_lower.endswith(".pdf"):
                text = extract_text_from_pdf(file_path)
            elif filename_lower.endswith(".txt"):
                text = extract_text_from_txt(file_path)
            else:
                logger.warning(f"Skipping unsupported file: {filename}")
                continue

            # Chunk text
            chunks = chunk_text(text, chunk_size, overlap)

            # Add doc_id to each chunk (remove extension case-insensitively)
            doc_id = filename
            if doc_id.lower().endswith(".pdf"):
                doc_id = doc_id[:-4]
            elif doc_id.lower().endswith(".txt"):
                doc_id = doc_id[:-4]
            for chunk in chunks:
                chunk["doc_id"] = doc_id

            all_chunks.extend(chunks)

    # Save to JSON
    try:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(all_chunks, f, indent=2, ensure_ascii=False)

        logger.success(f"Saved {len(all_chunks)} chunks to {output_path}")

    except Exception as e:
        logger.error(f"Failed to save chunks: {e}")
        raise ValueError(f"Failed to save: {e}")


def main() -> None:
    """Main entry for build_data"""
    import argparse

    parser = argparse.ArgumentParser(description="Build chunked data from documents")
    parser.add_argument("--input", default="raw_docs", help="Input directory")
    parser.add_argument("--output", default="processed_data/chunks.json", help="Output file")
    parser.add_argument("--chunk-size", type=int, default=500, help="Chunk size")
    parser.add_argument("--overlap", type=int, default=100, help="Overlap size")

    args = parser.parse_args()

    logger.add("logs/build_data.log", rotation="1 MB")

    logger.info("Starting document processing...")
    process_documents(
        args.input,
        args.output,
        args.chunk_size,
        args.overlap
    )
    logger.success("Document processing completed")


if __name__ == "__main__":
    main()