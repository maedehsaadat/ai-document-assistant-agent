import csv
import io
from pathlib import Path

import fitz
from docx import Document as WordDocument
from openpyxl import load_workbook
from pptx import Presentation

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.retrievers import BM25Retriever

from app.database import load_all_chunks


def _extract_pdf(data, filename):
    raw_docs = []
    with fitz.open(stream=data, filetype="pdf") as pdf:
        for page_num, page in enumerate(pdf, start=1):
            text = page.get_text("text").strip()
            if text:
                raw_docs.append(
                    Document(page_content=text, metadata={"source": filename, "page": page_num})
                )
    return raw_docs


def _extract_txt(data, filename):
    text = data.decode("utf-8-sig", errors="replace").strip()
    if not text:
        return []
    return [Document(page_content=text, metadata={"source": filename, "page": 1})]


def _extract_docx(data, filename):
    word_doc = WordDocument(io.BytesIO(data))
    parts = []
    for paragraph in word_doc.paragraphs:
        text = paragraph.text.strip()
        if text:
            parts.append(text)
    for table_index, table in enumerate(word_doc.tables, start=1):
        parts.append(f"Table {table_index}:")
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    combined_text = "\n".join(parts).strip()
    if not combined_text:
        return []
    return [Document(page_content=combined_text, metadata={"source": filename, "page": 1})]


def _extract_csv(data, filename):
    text = data.decode("utf-8-sig", errors="replace")
    if not text.strip():
        return []
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = []
    for row in csv.reader(io.StringIO(text), dialect):
        cleaned = [cell.strip() for cell in row]
        if any(cleaned):
            rows.append(" | ".join(cleaned))
    if not rows:
        return []
    return [Document(page_content="\n".join(rows), metadata={"source": filename, "page": 1})]


def _extract_xlsx(data, filename):
    workbook = load_workbook(filename=io.BytesIO(data), read_only=True, data_only=True)
    raw_docs = []
    try:
        for sheet_number, sheet in enumerate(workbook.worksheets, start=1):
            lines = [f"Worksheet: {sheet.title}"]
            for row in sheet.iter_rows(values_only=True):
                values = [str(value).strip() if value is not None else "" for value in row]
                if any(values):
                    lines.append(" | ".join(values))
            if len(lines) > 1:
                raw_docs.append(
                    Document(
                        page_content="\n".join(lines),
                        metadata={"source": filename, "page": sheet_number, "sheet": sheet.title},
                    )
                )
    finally:
        workbook.close()
    return raw_docs


def _extract_pptx(data, filename):
    presentation = Presentation(io.BytesIO(data))
    raw_docs = []
    for slide_number, slide in enumerate(presentation.slides, start=1):
        slide_parts = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                text = shape.text.strip()
                if text:
                    slide_parts.append(text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                    if any(cells):
                        slide_parts.append(" | ".join(cells))
        slide_text = "\n".join(slide_parts).strip()
        if slide_text:
            raw_docs.append(
                Document(page_content=slide_text, metadata={"source": filename, "page": slide_number})
            )
    return raw_docs


def extract_and_chunk(uploaded_file):
    filename = uploaded_file.name
    suffix = Path(filename).suffix.lower()
    data = uploaded_file.getvalue()
    extractors = {
        ".pdf": _extract_pdf,
        ".txt": _extract_txt,
        ".docx": _extract_docx,
        ".csv": _extract_csv,
        ".xlsx": _extract_xlsx,
        ".pptx": _extract_pptx,
    }
    extractor = extractors.get(suffix)
    if extractor is None:
        raise ValueError(
            "Unsupported file format. Supported formats: PDF, TXT, DOCX, CSV, XLSX and PPTX."
        )
    raw_docs = extractor(data, filename)
    if not raw_docs:
        raise ValueError(
            f"No readable text found in {filename}. The file may be empty or contain only images."
        )
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=700,
        chunk_overlap=100,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    return splitter.split_documents(raw_docs)


def build_retriever_from_database(conn, owner_id):
    rows = load_all_chunks(conn, owner_id)
    if not rows:
        return None
    docs = [
        Document(
            page_content=row["content"],
            metadata={"source": row["filename"], "page": row["page_number"]},
        )
        for row in rows
    ]
    retriever = BM25Retriever.from_documents(docs)
    retriever.k = min(4, len(docs))
    return retriever
