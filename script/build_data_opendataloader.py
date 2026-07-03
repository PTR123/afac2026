"""
Build Chunked Data using OpenDataLoader-PDF (Enhanced Version)

This script uses OpenDataLoader-PDF for higher quality PDF parsing:
- Better text extraction with format preservation
- Automatic table recognition and structure restoration
- Layout analysis (headers, paragraphs, tables)
- Bounding box coordinates for evidence tracing
"""

import json
import os
import re
from typing import Dict, List
from loguru import logger

try:
    import opendataloader_pdf
    HAS_OPEN_DATALADER = True
    logger.info("OpenDataLoader-PDF available")
except ImportError:
    HAS_OPEN_DATALADER = False
    logger.warning("OpenDataLoader-PDF not installed, using fallback")


def extract_text_with_opendataloader(pdf_path: str) -> Dict:
    """
    Extract structured data from PDF using OpenDataLoader-PDF.
    
    Args:
        pdf_path: Path to PDF file
        
    Returns:
        Dictionary with:
        - text: Full text content
        - elements: List of structured elements (headers, paragraphs, tables)
        - tables: List of extracted tables
        - metadata: Document metadata
    """
    if not HAS_OPEN_DATALADER:
        logger.warning("OpenDataLoader not available, using PyPDF2 fallback")
        from script.build_data import extract_text_from_pdf
        return {
            'text': extract_text_from_pdf(pdf_path),
            'elements': [],
            'tables': [],
            'metadata': {}
        }
    
    try:
        # Use OpenDataLoader-PDF
        result = opendataloader_pdf.convert(
            input_path=[pdf_path],
            output_dir=None,  # In-memory processing
            format="markdown,json"
        )
        
        # Extract structured data
        text_content = ""
        elements = []
        tables = []
        
        # Parse JSON output for structure
        if result and 'json' in result:
            for page_data in result['json']:
                # Add elements with bounding boxes
                for element in page_data.get('elements', []):
                    elements.append({
                        'type': element.get('type', 'text'),
                        'content': element.get('content', ''),
                        'bbox': element.get('bbox', []),
                        'page': element.get('page', 0)
                    })
                    
                    text_content += element.get('content', '') + "\n"
                
                # Extract tables
                for table in page_data.get('tables', []):
                    tables.append({
                        'content': table.get('content', ''),
                        'bbox': table.get('bbox', []),
                        'page': table.get('page', 0),
                        'rows': table.get('rows', [])
                    })
        
        logger.info(f"Extracted with OpenDataLoader: {len(elements)} elements, {len(tables)} tables")
        
        return {
            'text': text_content,
            'elements': elements,
            'tables': tables,
            'metadata': {
                'source': 'opendataloader',
                'pdf_path': pdf_path
            }
        }
        
    except Exception as e:
        logger.error(f"OpenDataLoader failed: {e}, using fallback")
        from script.build_data import extract_text_from_pdf
        return {
            'text': extract_text_from_pdf(pdf_path),
            'elements': [],
            'tables': [],
            'metadata': {'error': str(e)}
        }


def chunk_structured_data(
    data: Dict,
    doc_id: str,
    chunk_size: int = 500,
    overlap: int = 100
) -> List[Dict]:
    """
    Chunk structured data preserving element information.
    
    Args:
        data: Extracted structured data
        doc_id: Document ID
        chunk_size: Chunk size in characters
        overlap: Overlap between chunks
        
    Returns:
        List of chunk dictionaries with metadata
    """
    chunks = []
    
    # If we have structured elements, use them
    if data['elements']:
        current_chunk = ""
        chunk_elements = []
        
        for element in data['elements']:
            element_text = element['content']
            
            # If element is too large, split it
            if len(element_text) > chunk_size:
                # Save current chunk
                if current_chunk:
                    chunks.append({
                        'doc_id': doc_id,
                        'chunk_id': f"chunk_{len(chunks)}",
                        'content': current_chunk.strip(),
                        'elements': chunk_elements,
                        'has_table': False
                    })
                
                # Split large element
                for i in range(0, len(element_text), chunk_size - overlap):
                    chunk_text = element_text[i:i + chunk_size]
                    chunks.append({
                        'doc_id': doc_id,
                        'chunk_id': f"chunk_{len(chunks)}",
                        'content': chunk_text.strip(),
                        'elements': [element],
                        'has_table': False
                    })
                
                current_chunk = ""
                chunk_elements = []
            
            # Add element to current chunk
            elif len(current_chunk) + len(element_text) < chunk_size:
                current_chunk += element_text + "\n"
                chunk_elements.append(element)
            
            # Start new chunk
            else:
                if current_chunk:
                    chunks.append({
                        'doc_id': doc_id,
                        'chunk_id': f"chunk_{len(chunks)}",
                        'content': current_chunk.strip(),
                        'elements': chunk_elements,
                        'has_table': any(e['type'] == 'table' for e in chunk_elements)
                    })
                
                current_chunk = element_text + "\n"
                chunk_elements = [element]
        
        # Save final chunk
        if current_chunk:
            chunks.append({
                'doc_id': doc_id,
                'chunk_id': f"chunk_{len(chunks)}",
                'content': current_chunk.strip(),
                'elements': chunk_elements,
                'has_table': any(e['type'] == 'table' for e in chunk_elements)
            })
    
    # Add explicit table chunks
    for table in data['tables']:
        chunks.append({
            'doc_id': doc_id,
            'chunk_id': f"table_{len(chunks)}",
            'content': table['content'],
            'elements': [],
            'tables': [table],
            'has_table': True,
            'bbox': table.get('bbox', [])
        })
    
    # Fallback: simple text chunking if no structure
    if not chunks and data['text']:
        from script.build_data import chunk_text
        simple_chunks = chunk_text(data['text'], chunk_size, overlap)
        for chunk in simple_chunks:
            chunk['doc_id'] = doc_id
            chunk['elements'] = []
            chunk['has_table'] = False
            chunks.append(chunk)
    
    logger.info(f"Created {len(chunks)} chunks for {doc_id}")
    return chunks


def process_documents_enhanced(
    raw_docs_dir: str,
    output_path: str,
    chunk_size: int = 500,
    overlap: int = 100
) -> None:
    """
    Process all documents with enhanced OpenDataLoader-PDF.
    
    Args:
        raw_docs_dir: Directory with raw documents
        output_path: Path to output chunks.json
        chunk_size: Chunk size
        overlap: Overlap size
    """
    all_chunks = []
    
    # Iterate over all files recursively
    for root, dirs, files in os.walk(raw_docs_dir):
        for filename in files:
            file_path = os.path.join(root, filename)
            
            logger.info(f"Processing: {filename}")
            
            # Extract based on file type
            if filename.endswith(".pdf"):
                data = extract_text_with_opendataloader(file_path)
            elif filename.endswith(".txt"):
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = {
                        'text': f.read(),
                        'elements': [],
                        'tables': [],
                        'metadata': {}
                    }
            else:
                logger.warning(f"Skipping unsupported file: {filename}")
                continue
            
            # Chunk the data
            doc_id = filename.replace(".pdf", "").replace(".txt", "")
            chunks = chunk_structured_data(data, doc_id, chunk_size, overlap)
            
            all_chunks.extend(chunks)
    
    # Save to JSON
    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(all_chunks, f, indent=2, ensure_ascii=False)
        
        logger.success(f"Saved {len(all_chunks)} chunks to {output_path}")
        
    except Exception as e:
        logger.error(f"Failed to save chunks: {e}")
        raise ValueError(f"Failed to save: {e}")


def main() -> None:
    """Main entry for enhanced build_data"""
    import argparse
    
    parser = argparse.ArgumentParser(description="Build chunks with OpenDataLoader-PDF")
    parser.add_argument("--input", default="raw_docs", help="Input directory")
    parser.add_argument("--output", default="processed_data/chunks_enhanced.json", help="Output file")
    parser.add_argument("--chunk-size", type=int, default=500, help="Chunk size")
    parser.add_argument("--overlap", type=int, default=100, help="Overlap size")
    
    args = parser.parse_args()
    
    logger.add("logs/build_data_enhanced.log", rotation="1 MB")
    
    logger.info("Starting enhanced document processing...")
    process_documents_enhanced(
        args.input,
        args.output,
        args.chunk_size,
        args.overlap
    )
    logger.success("Enhanced document processing completed")


if __name__ == "__main__":
    main()
