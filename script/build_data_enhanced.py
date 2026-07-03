"""
Enhanced PDF Processing using pymupdf4llm (official baseline tool)

Improvements over basic PyPDF2:
- Preserves table structure (Markdown tables)
- Maintains document hierarchy (headers, sections)
- Better text quality and layout understanding
- Same tool used by official baseline
"""

import json
import os
import re
from typing import Dict, List
import pymupdf4llm
from loguru import logger


def extract_text_enhanced(pdf_path: str) -> str:
    """
    Extract text from PDF using pymupdf4llm.

    Preserves tables and document structure as Markdown.

    Args:
        pdf_path: Path to PDF file

    Returns:
        Markdown-formatted text content
    """
    try:
        md_text = pymupdf4llm.to_markdown(pdf_path)
        logger.info(f"Extracted with pymupdf4llm: {pdf_path} ({len(md_text)} chars)")
        return md_text
    except Exception as e:
        logger.error(f"pymupdf4llm failed for {pdf_path}: {e}")
        # Fallback to basic PyPDF2
        from script.build_data import extract_text_from_pdf
        return extract_text_from_pdf(pdf_path)


def extract_text_from_txt(txt_path: str) -> str:
    """Extract text from txt file."""
    with open(txt_path, "r", encoding="utf-8") as f:
        return f.read()


def extract_text_from_html(html_path: str) -> str:
    """
    Extract readable text from an HTML file.

    Strips tags/scripts/styles and collapses whitespace. Used for regulatory
    documents distributed as HTML (e.g. csrc_xxxx.html) that questions may
    reference. No semantic summarization — pure structural text extraction,
    which is compliant with competition preprocessing rules.

    Args:
        html_path: Path to HTML file

    Returns:
        Plain text content
    """
    try:
        with open(html_path, "r", encoding="utf-8", errors="ignore") as f:
            html = f.read()

        # Remove script/style blocks first (avoid leaking code as text)
        text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL | re.IGNORECASE)
        # Drop all tags
        text = re.sub(r"<[^>]+>", " ", text)
        # Unescape common HTML entities
        import html as html_lib
        text = html_lib.unescape(text)
        # Collapse whitespace
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()
    except Exception as e:
        logger.error(f"HTML extraction failed for {html_path}: {e}")
        return ""


def chunk_markdown(
    text: str,
    chunk_size: int = 800,
    overlap: int = 150
) -> List[Dict]:
    """
    Chunk markdown text preserving structure.

    Uses larger chunks (800 chars) to keep tables intact.

    Args:
        text: Markdown text
        chunk_size: Chunk size (larger for table preservation)
        overlap: Overlap size

    Returns:
        List of chunk dictionaries
    """
    chunks = []

    # Split by markdown headers first (preserve section boundaries)
    sections = re.split(r'(\n#{1,4}\s)', text)

    # Reconstruct sections with headers
    reconstructed = []
    i = 0
    while i < len(sections):
        if re.match(r'\n#{1,4}\s', sections[i]):
            # This is a header marker, combine with next section
            if i + 1 < len(sections):
                reconstructed.append(sections[i] + sections[i + 1])
                i += 2
            else:
                reconstructed.append(sections[i])
                i += 1
        else:
            if sections[i].strip():
                reconstructed.append(sections[i])
            i += 1

    # Now chunk each section
    for section in reconstructed:
        section = section.strip()
        if not section or len(section) < 20:
            continue

        # If section is small enough, keep as one chunk
        if len(section) <= chunk_size:
            chunks.append({
                "chunk_id": f"chunk_{len(chunks)}",
                "content": section,
                "start": 0,
                "end": len(section)
            })
        else:
            # Split large section with overlap
            start = 0
            while start < len(section):
                end = start + chunk_size
                chunk_content = section[start:end]

                # Try to break at sentence/line boundary
                if end < len(section):
                    # Find last newline or period
                    for sep in ['\n', '。', '.', '；']:
                        last_sep = chunk_content.rfind(sep)
                        if last_sep > chunk_size * 0.7:
                            end = start + last_sep + 1
                            chunk_content = section[start:end]
                            break

                if len(chunk_content) >= 50:
                    chunks.append({
                        "chunk_id": f"chunk_{len(chunks)}",
                        "content": chunk_content.strip(),
                        "start": start,
                        "end": end
                    })

                start = end - overlap

    logger.info(f"Created {len(chunks)} chunks (size~{chunk_size}, overlap={overlap})")
    return chunks


def process_documents_enhanced(
    raw_docs_dir: str,
    output_path: str,
    chunk_size: int = 800,
    overlap: int = 150
) -> None:
    """
    Process all documents with pymupdf4llm.

    Args:
        raw_docs_dir: Directory with raw documents
        output_path: Path to output chunks.json
        chunk_size: Chunk size
        overlap: Overlap size
    """
    all_chunks = []
    file_count = 0

    for root, dirs, files in os.walk(raw_docs_dir):
        for filename in files:
            file_path = os.path.join(root, filename)
            filename_lower = filename.lower()

            # Process PDF, TXT, and HTML (case-insensitive)
            if filename_lower.endswith(".pdf"):
                logger.info(f"Processing PDF: {filename}")
                text = extract_text_enhanced(file_path)
            elif filename_lower.endswith(".txt"):
                logger.info(f"Processing TXT: {filename}")
                text = extract_text_from_txt(file_path)
            elif filename_lower.endswith(".html") or filename_lower.endswith(".htm"):
                logger.info(f"Processing HTML: {filename}")
                text = extract_text_from_html(file_path)
            else:
                continue

            if not text or len(text) < 50:
                logger.warning(f"Empty text from {filename}, skipping")
                continue

            # Chunk text
            chunks = chunk_markdown(text, chunk_size, overlap)

            # Add doc_id (strip any known extension, case-insensitive)
            doc_id = filename
            for ext in (".pdf", ".txt", ".html", ".htm"):
                if doc_id.lower().endswith(ext):
                    doc_id = doc_id[: -len(ext)]
                    break

            for chunk in chunks:
                chunk["doc_id"] = doc_id

            all_chunks.extend(chunks)
            file_count += 1

    # Save
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(all_chunks, f, indent=2, ensure_ascii=False)

    logger.success(
        f"Processed {file_count} files, saved {len(all_chunks)} chunks to {output_path}"
    )


def main() -> None:
    """Main entry for enhanced build_data"""
    import argparse

    parser = argparse.ArgumentParser(description="Build chunks with pymupdf4llm")
    parser.add_argument("--input", default="raw_docs", help="Input directory")
    parser.add_argument("--output", default="processed_data/chunks_enhanced.json",
                        help="Output file")
    parser.add_argument("--chunk-size", type=int, default=800, help="Chunk size")
    parser.add_argument("--overlap", type=int, default=150, help="Overlap size")

    args = parser.parse_args()

    logger.add("logs/build_data_enhanced.log", rotation="1 MB")

    logger.info("Starting enhanced document processing with pymupdf4llm...")
    process_documents_enhanced(
        args.input,
        args.output,
        args.chunk_size,
        args.overlap
    )
    logger.success("Enhanced processing completed")


if __name__ == "__main__":
    main()