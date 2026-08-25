import csv
import io
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from typing import Iterable, List


DOI_VALUE_PATTERN = re.compile(r"(10\.\d{4,9}/[-._;()/:A-Z0-9]+)", re.IGNORECASE)

PAPER_FIELD_ALIASES = {
    "source_record_id": {"source_record_id", "record_id", "ut", "accession number"},
    "source_title": {"source_title", "title", "article title", "document title", "篇名", "题名", "标题"},
    "source_abstract": {"source_abstract", "abstract", "摘要"},
    "source_keywords": {"source_keywords", "keywords", "author keywords", "关键词"},
    "source_authors": {"source_authors", "authors", "author full names", "作者"},
    "source_year": {"source_year", "year", "publication year", "年份", "出版年"},
    "parse_status": {"parse_status"},
    "parse_reason": {"parse_reason"},
    "metadata_completeness": {"metadata_completeness"},
}


class DoiParseError(ValueError):
    pass


def parse_dois_from_upload(filename: str, content: bytes) -> List[str]:
    return [paper["doi"] for paper in parse_papers_from_upload(filename, content)]


def parse_papers_from_upload(filename: str, content: bytes) -> List[dict]:
    return _extract_papers_from_rows(read_rows_from_upload(filename, content))


def read_rows_from_upload(filename: str, content: bytes) -> List[List[str]]:
    """Read the first worksheet/table without discarding non-DOI source columns."""
    suffix = os.path.splitext(filename.lower())[1]
    if suffix == ".csv":
        return _read_csv_rows(content)
    elif suffix == ".xlsx":
        return _read_xlsx_rows(content)
    raise DoiParseError("仅支持 .csv 和 .xlsx 文件")


def normalize_doi(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""

    match = DOI_VALUE_PATTERN.search(text)
    if match:
        text = match.group(1)

    text = text.strip().strip(".;,")
    text = text.removeprefix("https://doi.org/")
    text = text.removeprefix("http://doi.org/")
    text = text.removeprefix("doi:")
    return text.strip()


def _extract_dois_from_rows(rows: Iterable[List[str]]) -> List[str]:
    return [paper["doi"] for paper in _extract_papers_from_rows(rows)]


def _extract_papers_from_rows(rows: Iterable[List[str]]) -> List[dict]:
    rows = list(rows)
    if not rows:
        raise DoiParseError("文件为空")

    header_index = None
    doi_column_index = None
    for index, row in enumerate(rows[:20]):
        normalized = [str(cell).strip().lower() for cell in row]
        if "doi" in normalized:
            header_index = index
            doi_column_index = normalized.index("doi")
            break

    if header_index is None or doi_column_index is None:
        raise DoiParseError("没有找到 doi 列，请确认表头中包含 doi")

    header = rows[header_index]
    header_lookup = {str(cell).strip().lower(): index for index, cell in enumerate(header)}

    def column_for(aliases: set[str]):
        for alias in aliases:
            if alias in header_lookup:
                return header_lookup[alias]
        return None

    field_columns = {field: column_for(aliases) for field, aliases in PAPER_FIELD_ALIASES.items()}
    seen = set()
    papers = []
    for row in rows[header_index + 1 :]:
        if doi_column_index >= len(row):
            continue
        doi = normalize_doi(row[doi_column_index])
        if not doi or not DOI_VALUE_PATTERN.fullmatch(doi):
            continue
        key = doi.lower()
        if key not in seen:
            seen.add(key)
            paper = {"doi": doi}
            for field, column_index in field_columns.items():
                paper[field] = (
                    str(row[column_index]).strip()
                    if column_index is not None and column_index < len(row)
                    else ""
                )
            papers.append(paper)

    if not papers:
        raise DoiParseError("doi 列中没有解析到有效 DOI")
    return papers


def _read_csv_rows(content: bytes) -> List[List[str]]:
    text = _decode_text(content)
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample)
    except csv.Error:
        dialect = csv.excel
    return list(csv.reader(io.StringIO(text), dialect))


def _decode_text(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def _read_xlsx_rows(content: bytes) -> List[List[str]]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            shared_strings = _read_shared_strings(archive)
            sheet_name = _first_sheet_path(archive)
            sheet_xml = archive.read(sheet_name)
    except (KeyError, zipfile.BadZipFile) as exc:
        raise DoiParseError("无法读取 xlsx 文件") from exc

    namespace = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    root = ET.fromstring(sheet_xml)
    rows = []
    for row in root.findall(".//x:sheetData/x:row", namespace):
        values = []
        current_column = 0
        for cell in row.findall("x:c", namespace):
            cell_ref = cell.attrib.get("r", "")
            target_column = _column_index_from_cell_ref(cell_ref)
            while current_column < target_column:
                values.append("")
                current_column += 1

            values.append(_xlsx_cell_value(cell, shared_strings, namespace))
            current_column += 1
        rows.append(values)
    return rows


def _read_shared_strings(archive: zipfile.ZipFile) -> List[str]:
    try:
        data = archive.read("xl/sharedStrings.xml")
    except KeyError:
        return []

    namespace = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    root = ET.fromstring(data)
    strings = []
    for item in root.findall("x:si", namespace):
        parts = [node.text or "" for node in item.findall(".//x:t", namespace)]
        strings.append("".join(parts))
    return strings


def _first_sheet_path(archive: zipfile.ZipFile) -> str:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    main_ns = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rel_ns = {"r": "http://schemas.openxmlformats.org/package/2006/relationships"}

    sheet = workbook.find(".//x:sheets/x:sheet", main_ns)
    if sheet is None:
        raise KeyError("no sheet")
    relationship_id = sheet.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]

    for relationship in rels.findall("r:Relationship", rel_ns):
        if relationship.attrib.get("Id") == relationship_id:
            target = relationship.attrib["Target"]
            if target.startswith("/"):
                target = target[1:]
            elif not target.startswith("xl/"):
                target = f"xl/{target}"
            return target
    raise KeyError("sheet relationship not found")


def _xlsx_cell_value(cell: ET.Element, shared_strings: List[str], namespace: dict) -> str:
    cell_type = cell.attrib.get("t")
    if cell_type == "inlineStr":
        return "".join(node.text or "" for node in cell.findall(".//x:t", namespace))

    value = cell.find("x:v", namespace)
    if value is None or value.text is None:
        return ""

    if cell_type == "s":
        index = int(value.text)
        return shared_strings[index] if index < len(shared_strings) else ""
    return value.text


def _column_index_from_cell_ref(cell_ref: str) -> int:
    letters = "".join(ch for ch in cell_ref if ch.isalpha())
    if not letters:
        return 0
    index = 0
    for letter in letters.upper():
        index = index * 26 + (ord(letter) - ord("A") + 1)
    return index - 1

