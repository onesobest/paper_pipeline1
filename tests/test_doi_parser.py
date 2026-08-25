import io
import unittest
import zipfile

from paper_web.doi_parser import DoiParseError, parse_dois_from_upload, parse_papers_from_upload


class DoiParserTest(unittest.TestCase):
    def test_preserves_structured_source_metadata(self):
        content = (
            "source_record_id,source_title,source_abstract,doi\n"
            "WOS:1,An ELISA study,Antibody detection,10.1000/test.1\n"
        ).encode("utf-8")
        papers = parse_papers_from_upload("papers.csv", content)
        self.assertEqual(papers[0]["source_record_id"], "WOS:1")
        self.assertEqual(papers[0]["source_title"], "An ELISA study")
        self.assertEqual(papers[0]["source_abstract"], "Antibody detection")

    def test_parse_csv_deduplicates_and_normalizes_doi(self):
        content = (
            "title,doi\n"
            "A,https://doi.org/10.1000/ABC.1\n"
            "B,doi:10.1000/abc.1\n"
            "C,not-a-doi\n"
            "D,10.2000/test-2\n"
        ).encode("utf-8")

        self.assertEqual(
            parse_dois_from_upload("papers.csv", content),
            ["10.1000/ABC.1", "10.2000/test-2"],
        )

    def test_parse_xlsx_first_sheet(self):
        content = make_minimal_xlsx([["title", "doi"], ["A", "10.1000/xyz"], ["B", ""]])
        self.assertEqual(parse_dois_from_upload("papers.xlsx", content), ["10.1000/xyz"])

    def test_missing_doi_column_raises(self):
        with self.assertRaises(DoiParseError):
            parse_dois_from_upload("papers.csv", b"title\nA\n")


def make_minimal_xlsx(rows):
    shared_strings = []
    shared_index = {}

    def shared(value):
        if value not in shared_index:
            shared_index[value] = len(shared_strings)
            shared_strings.append(value)
        return shared_index[value]

    sheet_rows = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for col_index, value in enumerate(row):
            ref = f"{chr(ord('A') + col_index)}{row_index}"
            index = shared(str(value))
            cells.append(f'<c r="{ref}" t="s"><v>{index}</v></c>')
        sheet_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    shared_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + "".join(f"<si><t>{value}</t></si>" for value in shared_strings)
        + "</sst>"
    )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/workbook.xml", WORKBOOK_XML)
        archive.writestr("xl/_rels/workbook.xml.rels", WORKBOOK_RELS_XML)
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        archive.writestr("xl/sharedStrings.xml", shared_xml)
    return buffer.getvalue()


WORKBOOK_XML = """<?xml version="1.0" encoding="UTF-8"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
 <sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>
</workbook>"""

WORKBOOK_RELS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>"""


if __name__ == "__main__":
    unittest.main()

