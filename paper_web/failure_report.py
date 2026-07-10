import re
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional
from xml.sax.saxutils import escape

from .library_profile import KNOWLEDGE_BASE_DIRS, LANGUAGE_DIRS


STATUS_LABELS = {
    "queued": "排队",
    "running": "运行中",
    "downloading": "下载中",
    "finished": "完成",
    "success": "成功",
    "failed": "失败",
    "broken": "损坏",
    "timeout": "超时",
    "skipped": "跳过",
    "interrupted": "中断",
    "error": "异常",
}

CHANNEL_LABELS = {
    "scihub": "渠道 1：Sci-Hub",
    "validation": "PDF 重新校验",
    "openalex": "渠道 2：OpenAlex/OA",
    "library": "渠道 3：图书馆/出版社",
}

FAILURE_STATUS_HINTS = {
    "failed": "下载渠道未能取得可用 PDF，常见原因包括目标站点无 PDF 链接、网络/代理超时、出版社访问受限或 DOI 解析失败。",
    "broken": "已取得文件但 PDF 校验未通过，可能是下载到 HTML 错误页、文件页数不足、文件损坏或原始链接返回非 PDF 内容。",
    "timeout": "下载过程超过设置的等待时间，通常与网络响应慢、代理不可用或目标站点长时间无响应有关。",
    "skipped": "系统按规则跳过该论文，通常是输入重复、状态不满足当前阶段或文件路径不符合导出要求。",
    "queued": "任务结束时仍处于排队状态，说明本轮未进入实际下载阶段。",
    "downloading": "任务结束时仍显示下载中，通常表示服务中断或线程未能正常写回最终状态。",
}

ERROR_CATEGORY_LABELS = {
    "rate_limit_429": "429 限流",
    "access_control_403_captcha": "403/验证码/访问控制",
    "no_pdf_link": "未找到 PDF 链接",
    "not_found_404": "404/DOI 未找到",
    "timeout": "超时",
    "network_dns_tls_proxy": "网络/DNS/TLS/代理",
    "not_pdf_html": "返回 HTML 或非 PDF",
    "pdf_validation_broken": "PDF 校验失败",
    "unknown": "未分类",
    "": "未分类",
}


def generate_failure_report(report_data: Dict, output_dir: Path, now: Optional[datetime] = None) -> Optional[Path]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    now = now or datetime.now()
    target = _next_report_path(output_dir, now)

    document_xml = _document_xml(report_data, now)
    _write_docx(target, document_xml)
    return target


def _next_report_path(output_dir: Path, now: datetime) -> Path:
    date_text = now.strftime("%Y%m%d")
    pattern = re.compile(rf"^失败详细-{date_text}-(\d+)\.docx$")
    max_seq = 0
    for path in output_dir.glob(f"失败详细-{date_text}-*.docx"):
        match = pattern.match(path.name)
        if match:
            max_seq = max(max_seq, int(match.group(1)))
    return output_dir / f"失败详细-{date_text}-{max_seq + 1:03d}.docx"


def _document_xml(report_data: Dict, now: datetime) -> str:
    job = report_data
    items = report_data.get("items") or []
    attempts_by_item = defaultdict(list)
    for attempt in report_data.get("attempts") or []:
        attempts_by_item[attempt["item_id"]].append(attempt)

    paragraphs = []
    paragraphs.append(_paragraph("论文下载失败详情说明", style="Title"))
    paragraphs.append(_paragraph(f"生成时间：{now.strftime('%Y-%m-%d %H:%M:%S')}", style="Meta"))
    paragraphs.append(_paragraph(f"任务 ID：{job.get('id', '-')}", style="Meta"))
    paragraphs.append(_paragraph(f"源文件：{job.get('filename', '-')}", style="Meta"))
    paragraphs.append(_paragraph(f"知识库/语言：{_library_label(job)}", style="Meta"))

    paragraphs.append(_heading("一、任务概况", 1))
    summary_rows = [
        ["总数", str(job.get("total", 0))],
        ["成功", str(job.get("success", 0))],
        ["失败", str(job.get("failed", 0))],
        ["损坏", str(job.get("broken", 0))],
        ["超时", str(job.get("timeout", 0))],
        ["跳过", str(job.get("skipped", 0))],
        ["任务状态", STATUS_LABELS.get(job.get("status"), job.get("status", "-"))],
        ["任务消息", job.get("message") or "-"],
    ]
    paragraphs.append(_table([["项目", "数值"], *summary_rows], [2400, 6960]))

    paragraphs.append(_heading("二、失败原因总体解释", 1))
    if not items:
        paragraphs.append(_paragraph("本次任务没有失败、损坏、超时或跳过的论文记录。"))
    else:
        status_counts = Counter(item["status"] for item in items)
        explanation_rows = [["状态", "数量", "解释说明"]]
        for status, count in status_counts.most_common():
            explanation_rows.append([
                STATUS_LABELS.get(status, status),
                str(count),
                FAILURE_STATUS_HINTS.get(status, "请结合单篇论文的最终原因和渠道尝试记录判断。"),
            ])
        paragraphs.append(_table(explanation_rows, [1500, 900, 6960]))
        category_counts = Counter(item.get("error_category") or "unknown" for item in items)
        category_rows = [["失败分类", "数量"]]
        for category, count in category_counts.most_common():
            category_rows.append([ERROR_CATEGORY_LABELS.get(category, category), str(count)])
        paragraphs.append(_paragraph("失败分类统计："))
        paragraphs.append(_table(category_rows, [3600, 1200]))

    paragraphs.append(_heading("三、渠道阶段概况", 1))
    phase_rows = [["阶段", "状态", "完成/总数", "成功", "失败", "损坏"]]
    for phase in report_data.get("phases") or []:
        phase_rows.append([
            phase.get("label") or CHANNEL_LABELS.get(phase.get("phase_key"), phase.get("phase_key", "-")),
            STATUS_LABELS.get(phase.get("status"), phase.get("status", "-")),
            f"{phase.get('completed', 0)}/{phase.get('total', 0)}",
            str(phase.get("success", 0)),
            str(phase.get("failed", 0)),
            str(phase.get("broken", 0)),
        ])
    paragraphs.append(_table(phase_rows, [2600, 1200, 1400, 1000, 1000, 1000]))

    paragraphs.append(_heading("四、单篇失败详情", 1))
    if not items:
        paragraphs.append(_paragraph("无失败详情。"))
    for index, item in enumerate(items, 1):
        paragraphs.append(_heading(f"{index}. {item.get('doi', '-')}", 2))
        paragraphs.append(_paragraph(f"最终状态：{STATUS_LABELS.get(item.get('status'), item.get('status', '-'))}"))
        category = item.get("error_category") or "unknown"
        paragraphs.append(_paragraph(f"失败分类：{ERROR_CATEGORY_LABELS.get(category, category)}"))
        paragraphs.append(_paragraph(f"最终原因：{_clean_text(item.get('error') or '无详细错误信息')}"))
        attempts = attempts_by_item.get(item["id"], [])
        if attempts:
            rows = [["渠道", "次数", "状态", "分类", "说明"]]
            for attempt in attempts:
                attempt_category = attempt.get("error_category") or "unknown"
                rows.append([
                    CHANNEL_LABELS.get(attempt.get("channel"), attempt.get("channel", "-")),
                    str(attempt.get("attempt_no", "-")),
                    STATUS_LABELS.get(attempt.get("status"), attempt.get("status", "-")),
                    ERROR_CATEGORY_LABELS.get(attempt_category, attempt_category),
                    _clean_text(attempt.get("error") or "无错误信息"),
                ])
            paragraphs.append(_table(rows, [1500, 600, 900, 1600, 4760]))
        else:
            paragraphs.append(_paragraph("渠道尝试记录：无。"))

    body = "".join(paragraphs)
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    {body}
    <w:sectPr>
      <w:pgSz w:w="12240" w:h="15840"/>
      <w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="708" w:footer="708" w:gutter="0"/>
    </w:sectPr>
  </w:body>
</w:document>"""


def _library_label(job: Dict) -> str:
    knowledge_base = KNOWLEDGE_BASE_DIRS.get(job.get("knowledge_base"), "未分类知识库")
    language = LANGUAGE_DIRS.get(job.get("language"), "未分类语言")
    return f"{knowledge_base}/{language}"


def _clean_text(value: str) -> str:
    return " ".join(str(value).replace("\r", "\n").split())


def _heading(text: str, level: int) -> str:
    return _paragraph(text, style=f"Heading{level}")


def _paragraph(text: str, style: str = "Normal") -> str:
    return f"""
    <w:p>
      <w:pPr><w:pStyle w:val="{style}"/></w:pPr>
      <w:r><w:t xml:space="preserve">{escape(str(text))}</w:t></w:r>
    </w:p>"""


def _table(rows: List[List[str]], widths: List[int]) -> str:
    grid = "".join(f'<w:gridCol w:w="{width}"/>' for width in widths)
    table_rows = []
    for row_index, row in enumerate(rows):
        cells = []
        for cell_index, value in enumerate(row):
            width = widths[min(cell_index, len(widths) - 1)]
            fill = '<w:shd w:fill="F2F4F7"/>' if row_index == 0 else ""
            bold = "<w:b/>" if row_index == 0 else ""
            cells.append(f"""
              <w:tc>
                <w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{fill}</w:tcPr>
                <w:p>
                  <w:pPr><w:spacing w:after="80" w:line="280" w:lineRule="auto"/></w:pPr>
                  <w:r><w:rPr>{bold}</w:rPr><w:t xml:space="preserve">{escape(str(value))}</w:t></w:r>
                </w:p>
              </w:tc>""")
        table_rows.append(f"<w:tr>{''.join(cells)}</w:tr>")
    return f"""
    <w:tbl>
      <w:tblPr>
        <w:tblW w:w="9360" w:type="dxa"/>
        <w:tblInd w:w="120" w:type="dxa"/>
        <w:tblBorders>
          <w:top w:val="single" w:sz="4" w:space="0" w:color="D0D5DD"/>
          <w:left w:val="single" w:sz="4" w:space="0" w:color="D0D5DD"/>
          <w:bottom w:val="single" w:sz="4" w:space="0" w:color="D0D5DD"/>
          <w:right w:val="single" w:sz="4" w:space="0" w:color="D0D5DD"/>
          <w:insideH w:val="single" w:sz="4" w:space="0" w:color="D0D5DD"/>
          <w:insideV w:val="single" w:sz="4" w:space="0" w:color="D0D5DD"/>
        </w:tblBorders>
        <w:tblCellMar>
          <w:top w:w="80" w:type="dxa"/>
          <w:left w:w="120" w:type="dxa"/>
          <w:bottom w:w="80" w:type="dxa"/>
          <w:right w:w="120" w:type="dxa"/>
        </w:tblCellMar>
      </w:tblPr>
      <w:tblGrid>{grid}</w:tblGrid>
      {''.join(table_rows)}
    </w:tbl>"""


def _write_docx(path: Path, document_xml: str) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", _content_types_xml())
        package.writestr("_rels/.rels", _root_rels_xml())
        package.writestr("docProps/app.xml", _app_xml())
        package.writestr("docProps/core.xml", _core_xml())
        package.writestr("word/_rels/document.xml.rels", _document_rels_xml())
        package.writestr("word/document.xml", document_xml)
        package.writestr("word/styles.xml", _styles_xml())
        package.writestr("word/settings.xml", _settings_xml())


def _content_types_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
  <Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>"""


def _root_rels_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>"""


def _document_rels_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>"""


def _app_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
  xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <Application>paper_pipeline</Application>
</Properties>"""


def _core_xml() -> str:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
  xmlns:dc="http://purl.org/dc/elements/1.1/"
  xmlns:dcterms="http://purl.org/dc/terms/"
  xmlns:dcmitype="http://purl.org/dc/dcmitype/"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>论文下载失败详情说明</dc:title>
  <dc:creator>paper_pipeline</dc:creator>
  <cp:lastModifiedBy>paper_pipeline</cp:lastModifiedBy>
  <dcterms:created xsi:type="dcterms:W3CDTF">{stamp}</dcterms:created>
  <dcterms:modified xsi:type="dcterms:W3CDTF">{stamp}</dcterms:modified>
</cp:coreProperties>"""


def _settings_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:zoom w:percent="100"/>
  <w:defaultTabStop w:val="720"/>
</w:settings>"""


def _styles_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:docDefaults>
    <w:rPrDefault>
      <w:rPr><w:rFonts w:ascii="Calibri" w:eastAsia="Microsoft YaHei" w:hAnsi="Calibri"/><w:sz w:val="22"/></w:rPr>
    </w:rPrDefault>
    <w:pPrDefault>
      <w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr>
    </w:pPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:qFormat/>
    <w:rPr><w:rFonts w:ascii="Calibri" w:eastAsia="Microsoft YaHei" w:hAnsi="Calibri"/><w:sz w:val="22"/></w:rPr>
    <w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Title">
    <w:name w:val="Title"/>
    <w:basedOn w:val="Normal"/>
    <w:qFormat/>
    <w:rPr><w:b/><w:color w:val="0B2545"/><w:sz w:val="40"/></w:rPr>
    <w:pPr><w:spacing w:before="0" w:after="160"/></w:pPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Meta">
    <w:name w:val="Meta"/>
    <w:basedOn w:val="Normal"/>
    <w:rPr><w:color w:val="555555"/><w:sz w:val="20"/></w:rPr>
    <w:pPr><w:spacing w:after="60"/></w:pPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:basedOn w:val="Normal"/>
    <w:qFormat/>
    <w:rPr><w:b/><w:color w:val="2E74B5"/><w:sz w:val="32"/></w:rPr>
    <w:pPr><w:keepNext/><w:spacing w:before="320" w:after="160"/></w:pPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading2">
    <w:name w:val="heading 2"/>
    <w:basedOn w:val="Normal"/>
    <w:qFormat/>
    <w:rPr><w:b/><w:color w:val="2E74B5"/><w:sz w:val="26"/></w:rPr>
    <w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/></w:pPr>
  </w:style>
</w:styles>"""
