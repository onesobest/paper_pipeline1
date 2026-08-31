"""Shared pre-download relevance checks and post-download PDF identity validation."""

from __future__ import annotations

import os
import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, Iterable

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover - deployment dependency
    PdfReader = None

from .doi_parser import normalize_doi
from .metadata import _online_record, _pdf_record


TITLE_ACCEPT_THRESHOLD = float(os.environ.get("PAPER_TITLE_ACCEPT_THRESHOLD", "0.85"))
TITLE_REVIEW_THRESHOLD = float(os.environ.get("PAPER_TITLE_REVIEW_THRESHOLD", "0.65"))
PDF_TITLE_ACCEPT_THRESHOLD = float(os.environ.get("PAPER_PDF_TITLE_ACCEPT_THRESHOLD", "0.78"))
PDF_TITLE_REVIEW_THRESHOLD = float(os.environ.get("PAPER_PDF_TITLE_REVIEW_THRESHOLD", "0.55"))
REQUIRE_LIVESTOCK_CONTEXT = os.environ.get("PAPER_REQUIRE_LIVESTOCK_CONTEXT", "false").lower() == "true"
FULLTEXT_MAX_PAGES = max(0, int(os.environ.get("PAPER_AUDIT_FULLTEXT_MAX_PAGES", "0")))
FULLTEXT_CHAR_LIMIT = max(50000, int(os.environ.get("PAPER_AUDIT_FULLTEXT_CHAR_LIMIT", "500000")))
FULLTEXT_MIN_CHARS = max(1000, int(os.environ.get("PAPER_AUDIT_FULLTEXT_MIN_CHARS", "5000")))

DOI_PATTERN = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.IGNORECASE)

RULE_VERSION = "2026-08-26-client-confirmation-4.0-supplemental"

# 《论文下载确认(2)》中的明确调整优先于通用排除词：
# “材料表征”在具体命中词表中被标记为保留，因此它本身不再作为排除证据。
CLIENT_NEUTRAL_EXCLUSION_TERMS = (
    "material characterization",
    "材料表征",
)

# 普通人类医学只保留“检测方法研究”。单纯病例、测序或生物标志物研究
# 仍排除；若论文明确在开发/评价检测方法，则不因同时出现这些词而排除。
HUMAN_METHOD_TERMS = (
    "detection method", "detection assay", "diagnostic method", "diagnostic assay", "diagnostic test",
    "screening method", "surveillance method", "assay development", "assay validation",
    "method development", "method validation", "test development", "test validation",
    "immunoassay", "elisa", "enzyme-linked immunosorbent", "immunochromatograph",
    "lateral flow", "immunosensor", "serological assay", "serological diagn",
    "pcr", "qpcr", "q-pcr", "rt-pcr", "rt pcr", "lamp assay",
    "loop-mediated isothermal", "western blot", "immunofluorescence",
    "immunohistochemistry", "neutralization assay", "neutralisation assay",
    "检测方法", "检测试验", "诊断方法", "诊断试验", "筛查方法", "监测方法", "方法开发",
    "方法建立", "方法评价", "方法验证", "免疫检测", "免疫诊断", "免疫分析",
    "酶联免疫", "免疫层析", "侧向流", "免疫传感", "血清学诊断",
    "聚合酶链式反应", "核酸扩增", "蛋白质印迹", "免疫荧光", "免疫组化",
    "免疫组织化学", "中和试验",
)
HUMAN_METHOD_STUDY_TERMS = (
    "develop", "development", "establish", "establishment", "validate", "validation",
    "evaluate", "evaluation", "performance", "sensitivity", "specificity", "accuracy",
    "optimization", "platform", "method", "assay",
    "开发", "建立", "验证", "评价", "性能", "灵敏度", "特异性", "准确性", "优化",
    "平台", "方法", "试验",
)
HUMAN_CASE_TERMS = (
    "case report", "case reports", "case series", "clinical case", "patient case",
    "病例报告", "病例分析", "个案报告", "临床病例", "病例系列",
)
HUMAN_SEQUENCE_BIOMARKER_TERMS = (
    "sequencing", "whole genome sequence", "genome sequencing", "transcriptome",
    "transcriptomics", "biomarker", "biomarkers", "gene signature",
    "测序", "全基因组序列", "基因组测序", "转录组", "生物标志物", "基因特征",
)

RELEVANCE_RULES = {
    "antigen_antibody_detection": {
        "strong_positive": (
            "antigen detection", "antibody detection", "antigen-antibody", "antigen antibody",
            "immunoassay", "immunodiagn", "serological diagn", "serodiagn",
            "serological assay", "antibody assay", "antigen assay",
            "enzyme-linked immunosorbent", "elisa", "lateral flow immun", "immunochromatograph",
            "immunosensor", "antibody-based detection", "抗原检测", "抗体检测", "抗原抗体",
            "免疫检测", "免疫诊断", "血清学诊断", "酶联免疫", "免疫层析", "免疫传感",
            "pcr", "polymerase chain reaction", "rt-pcr", "rt pcr", "qpcr", "q-pcr",
            "lamp assay", "loop-mediated isothermal", "sequencing", "nucleic acid detection",
            "molecular detection", "epidemiology", "epidemiological", "prevalence",
            "seroprevalence", "surveillance", "pathogen typing", "molecular typing",
            "pathogen transmission", "pathogenesis", "virulence", "antimicrobial resistance",
            "drug resistance", "antigen structure", "antibody function", "epitope",
            "immune mechanism", "protein expression", "protein purification", "antibody production",
            "antibody preparation", "mycotoxin", "aflatoxin", "drug residue", "antibiotic residue",
            "veterinary drug residue", "biomarker detection", "tumor immunodetection",
            "cancer biomarker", "western blot", "immunofluorescence", "immunohistochemistry",
            "neutralization assay", "neutralisation assay",
            "聚合酶链式反应", "核酸检测", "核酸扩增", "测序", "流行病学", "流行率",
            "血清流行率", "监测", "病原分型", "分子分型", "病原传播", "致病机制",
            "毒力", "耐药性", "抗原结构", "抗体功能", "表位", "免疫机制", "蛋白表达",
            "蛋白纯化", "抗体制备", "抗体生产", "真菌毒素", "黄曲霉毒素", "药物残留",
            "抗生素残留", "兽药残留", "生物标志物检测", "肿瘤免疫检测", "蛋白质印迹",
            "免疫荧光", "免疫组化", "免疫组织化学", "中和试验",
        ),
        "required_groups": (
            ("antigen", "antibody", "immun", "serolog", "抗原", "抗体", "免疫", "血清学"),
            ("detect", "diagnos", "assay", "sensor", "elisa", "lateral flow", "检测", "诊断", "测定", "传感", "层析"),
        ),
        "negative": (
            "geological", "mineral analysis", "petrochemical", "cosmetic ingredient",
            "plant disease", "therapeutic antibody",
            "antibody drug", "antibody-drug conjugate", "cancer antibody therapy",
            "石油化工", "地质矿物", "化妆品成分", "植物病害",
            "治疗性抗体", "抗体药物", "抗体偶联药物", "肿瘤抗体治疗",
        ),
        "conditional_negative": (
            "air pollution", "soil pollution", "water pollution", "environmental pollutant",
            "土壤污染", "大气污染", "水体污染", "环境污染物",
        ),
        "conditional_override": (
            "antigen detection", "antibody detection", "immunoassay", "immunodiagn",
            "serological diagn", "serodiagn", "serological assay", "antibody assay",
            "antigen assay", "enzyme-linked immunosorbent", "elisa", "lateral flow immun",
            "immunochromatograph", "immunosensor", "antibody-based detection",
            "抗原检测", "抗体检测", "免疫检测", "免疫诊断", "血清学诊断", "酶联免疫",
            "免疫层析", "免疫传感",
        ),
        "human_context": (
            "human", "patient", "patients", "clinical", "cancer", "tumor", "carcinoma",
            "人类", "患者", "临床", "癌症", "肿瘤", "癌",
        ),
        "human_detection": (
            "detect", "diagnos", "assay", "screening", "surveillance", "pcr", "qpcr",
            "rt-pcr", "sequencing", "western blot", "immunofluorescence",
            "immunohistochemistry", "neutralization", "biomarker", "检测", "诊断", "测定",
            "筛查", "监测", "聚合酶链式反应", "核酸扩增", "测序", "蛋白质印迹",
            "免疫荧光", "免疫组化", "免疫组织化学", "中和试验", "生物标志物",
        ),
        "review": ("chromatography", "mass spectrometry", "色谱", "质谱"),
    },
    "vaccine_vector": {
        "strong_positive": (
            "vaccine vector", "vectored vaccine", "viral vector vaccine", "viral-vectored vaccine",
            "viral vector based vaccine", "vector based vaccine", "recombinant vector vaccine",
            "bacterial vector vaccine", "vaccine delivery vector", "vaccine delivery system",
            "bacterial vector based vaccine",
            "nanoparticle vaccine", "nanovaccine", "dna vaccine delivery", "rna vaccine delivery",
            "adenovirus-vectored", "adenoviral vector vaccine", "poxvirus vector vaccine",
            "gene therapy vector", "cancer gene therapy", "expression vector", "protein expression vector",
            "recombinant protein expression", "heterologous expression", "plasmid construction",
            "recombinant protein production", "recombinant protein preparation", "protein purification",
            "vaccine antigen", "antigen design", "immunogen design", "epitope design", "immunogenicity",
            "protein design", "expression system", "protein expression", "recombinant protein",
            "recombinant plasmid", "expression plasmid", "plasmid vector", "vector construction",
            "cloning vector", "gene therapy", "gene delivery", "aav vector", "lentiviral vector",
            "recombinant antigen", "antigen expression", "subunit vaccine",
            "adjuvant", "vaccine adjuvant", "nanomaterial", "nanomaterials", "nanoparticle",
            "liposome", "plga", "chitosan", "virus-like particle", "virus like particle",
            "outer membrane vesicle", "omv", "exosome", "electroporation", "human vaccine",
            "novel vaccine", "vaccine process", "vaccine manufacturing", "vaccine production",
            "vaccine technology", "cancer vaccine", "therapeutic vaccine", "attenuated vaccine",
            "疫苗载体", "载体疫苗", "病毒载体疫苗", "细菌载体疫苗", "疫苗递送",
            "纳米疫苗", "核酸疫苗递送", "基因治疗载体", "癌症基因治疗", "表达载体",
            "蛋白表达载体", "重组蛋白表达", "异源表达", "质粒构建", "重组蛋白制备",
            "重组蛋白生产", "蛋白纯化", "疫苗抗原", "抗原设计", "免疫原设计",
            "表位设计", "免疫原性", "蛋白质设计", "蛋白设计", "表达系统", "蛋白表达",
            "重组蛋白", "重组质粒", "表达质粒", "质粒载体", "载体构建", "克隆载体",
            "基因治疗", "基因递送", "腺相关病毒载体", "慢病毒载体", "重组抗原",
            "抗原表达", "亚单位疫苗",
            "佐剂", "疫苗佐剂", "纳米材料", "纳米颗粒", "脂质体", "壳聚糖", "病毒样颗粒",
            "外膜囊泡", "外泌体", "电穿孔", "人用疫苗", "新型疫苗", "疫苗工艺",
            "疫苗生产", "疫苗制造", "疫苗技术", "癌症疫苗", "治疗性疫苗", "减毒疫苗",
        ),
        "required_groups": (
            ("vaccine", "vaccination", "immunization", "疫苗", "免疫接种"),
            ("vector", "delivery", "adenovirus", "poxvirus", "bacterial carrier", "nanoparticle", "liposome", "lipid nanoparticle", "载体", "递送", "腺病毒", "痘病毒", "细菌载体", "纳米颗粒", "脂质体"),
        ),
        "negative": (
            "enzyme engineering", "metabolic engineering", "cell factory",
            "plant disease", "plant pathology", "plant molecular biology", "plant biotechnology",
            "agricultural plant research", "crop research", "酶工程", "代谢工程", "细胞工厂",
            "植物病害", "植物疾病", "植物病理", "植物分子生物学", "植物生物技术",
            "农业植物研究", "作物研究",
        ),
        "conditional_negative": (
            "geological", "mineral analysis", "petrochemical", "cosmetic ingredient",
            "石油化工", "地质矿物", "化妆品成分",
        ),
        "conditional_override": (
            "adjuvant", "nanomaterial", "nanomaterials", "nanoparticle", "liposome", "plga",
            "chitosan", "佐剂", "纳米材料", "纳米颗粒", "脂质体", "壳聚糖",
        ),
        "human_context": (),
        "human_detection": (),
        "review": (),
    },
}

RULES_PATH = Path(os.environ.get("PAPER_PIPELINE_QUALITY_RULES", Path(__file__).with_name("quality_rules.json")))
if RULES_PATH.is_file():
    try:
        configured_rules = json.loads(RULES_PATH.read_text(encoding="utf-8"))
        if isinstance(configured_rules, dict):
            metadata = configured_rules.get("_meta") or {}
            if isinstance(metadata, dict) and metadata.get("version"):
                RULE_VERSION = str(metadata["version"])
            for knowledge_base, configured in configured_rules.items():
                if knowledge_base in RELEVANCE_RULES and isinstance(configured, dict):
                    fallback = RELEVANCE_RULES[knowledge_base]
                    RELEVANCE_RULES[knowledge_base] = {
                        "strong_positive": tuple(configured.get("strong_positive") or configured.get("positive") or fallback["strong_positive"]),
                        "document_positive": tuple(configured.get("document_positive") or fallback.get("document_positive") or ()),
                        "broad_positive": tuple(configured.get("broad_positive") or fallback.get("broad_positive") or ()),
                        "required_groups": tuple(tuple(group) for group in (configured.get("required_groups") or fallback["required_groups"])),
                        "negative": tuple(configured["negative"] if "negative" in configured else fallback["negative"]),
                        "conditional_negative": tuple(configured["conditional_negative"] if "conditional_negative" in configured else fallback.get("conditional_negative") or ()),
                        "conditional_override": tuple(configured["conditional_override"] if "conditional_override" in configured else fallback.get("conditional_override") or ()),
                        "human_context": tuple(configured["human_context"] if "human_context" in configured else fallback.get("human_context") or ()),
                        "human_detection": tuple(configured["human_detection"] if "human_detection" in configured else fallback.get("human_detection") or ()),
                        "review": tuple(configured.get("review") or fallback.get("review") or ()),
                        "confirmed_keep_by_reason": {
                            str(reason): tuple(terms)
                            for reason, terms in (
                                configured.get("confirmed_keep_by_reason")
                                or fallback.get("confirmed_keep_by_reason")
                                or {}
                            ).items()
                            if isinstance(terms, (list, tuple))
                        },
                        "confirmed_keep_no_core_evidence": bool(configured.get("confirmed_keep_no_core_evidence", fallback.get("confirmed_keep_no_core_evidence", False))),
                    }
    except (OSError, json.JSONDecodeError):
        pass

LIVESTOCK_TERMS = (
    "veterinary", "livestock", "poultry", "swine", "porcine", "bovine", "cattle", "chicken",
    "avian", "duck", "goose", "sheep", "goat", "equine", "animal disease", "zoonotic",
    "兽医", "畜禽", "养殖", "猪", "牛", "羊", "鸡", "鸭", "鹅", "动物疫病", "人兽共患",
)


def normalize_title(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).lower()
    text = re.sub(r"\b(?:retracted|retraction|corrigendum|erratum)\b", " ", text)
    text = re.sub(r"[^\w\u4e00-\u9fff]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def title_similarity(left: object, right: object) -> float:
    a, b = normalize_title(left), normalize_title(right)
    if not a or not b:
        return 0.0
    sequence = SequenceMatcher(None, a, b).ratio()
    a_tokens, b_tokens = set(a.split()), set(b.split())
    token_score = len(a_tokens & b_tokens) / max(1, len(a_tokens | b_tokens))
    containment = min(len(a), len(b)) / max(len(a), len(b)) if a in b or b in a else 0.0
    return round(max(sequence, token_score, containment), 4)


def _classify_relevance(knowledge_base: str, title: str = "", abstract: str = "", keywords: str = "") -> Dict:
    rules = RELEVANCE_RULES.get(knowledge_base)
    if not rules:
        return result("manual_review", 0.0, "未知知识库，无法应用相关性规则")
    title_text = normalize_title(title)
    abstract_text = normalize_title(abstract)
    keywords_text = normalize_title(keywords)
    text = normalize_title(" ".join((title, abstract, keywords)))
    strong_positive = matched_terms(text, rules["strong_positive"])
    document_positive = matched_terms(text, rules.get("document_positive") or ())
    broad_positive = matched_terms(text, rules.get("broad_positive") or ())
    group_hits = [matched_terms(text, group) for group in rules["required_groups"]]
    grouped_positive = bool(group_hits) and all(group_hits)
    positive = unique_values(strong_positive + document_positive + [term for hits in group_hits for term in hits])
    active_negative_terms = _active_exclusion_terms(rules["negative"])
    title_negative = matched_terms(title_text, active_negative_terms)
    abstract_negative = matched_terms(abstract_text, active_negative_terms)
    keywords_negative = matched_terms(keywords_text, active_negative_terms)
    conditional_terms = _active_exclusion_terms(rules.get("conditional_negative") or ())
    title_conditional_negative = matched_terms(title_text, conditional_terms)
    abstract_conditional_negative = matched_terms(abstract_text, conditional_terms)
    keywords_conditional_negative = matched_terms(keywords_text, conditional_terms)
    conditional_negative = unique_values(
        title_conditional_negative + abstract_conditional_negative + keywords_conditional_negative
    )
    conditional_override = matched_terms(text, rules.get("conditional_override") or ())
    human_context = matched_terms(text, rules.get("human_context") or ())
    human_detection = matched_terms(text, HUMAN_METHOD_TERMS)
    human_method_study = matched_terms(text, HUMAN_METHOD_STUDY_TERMS)
    human_case = matched_terms(text, HUMAN_CASE_TERMS)
    human_sequence_biomarker = matched_terms(text, HUMAN_SEQUENCE_BIOMARKER_TERMS)
    negative = unique_values(title_negative + abstract_negative + keywords_negative + conditional_negative)
    review = matched_terms(text, rules.get("review") or ())
    livestock = matched_terms(text, LIVESTOCK_TERMS)
    # The client search document supplies positive evidence; it does not
    # require reproducing every original AND clause during quality review.
    direct_evidence = bool(strong_positive) or bool(document_positive) or grouped_positive
    score = min(1.0, (0.7 if direct_evidence else 0.0) + min(0.15, len(positive) * 0.03) + (0.15 if livestock else 0.0))

    if human_context and human_case and not human_method_study:
        return relevance_result(
            "rejected", 0.0,
            f"普通人类医学仅为病例研究，不属于检测方法研究：{', '.join(human_case[:6])}",
            positive, negative, livestock, review, group_hits,
        )
    if human_context and human_sequence_biomarker and not human_detection:
        return relevance_result(
            "rejected", 0.0,
            f"普通人类医学仅涉及测序或生物标志物，未发现检测方法研究证据：{', '.join(human_sequence_biomarker[:6])}",
            positive, negative, livestock, review, group_hits,
        )
    if human_context and not human_detection and not document_positive:
        return relevance_result(
            "rejected", 0.0,
            "普通人类医学论文未发现检测方法研究主题",
            positive, negative, livestock, review, group_hits,
        )

    # A strong exclusion direction in the title describes the paper's central
    # topic and therefore takes precedence over positive terms elsewhere.
    if title_negative:
        return relevance_result(
            "rejected",
            0.0,
            f"标题命中强排除词：{', '.join(title_negative[:6])}",
            positive,
            negative,
            livestock,
            review,
            group_hits,
        )

    # Abstract/keyword exclusions are strong evidence, but a simultaneous
    # direct core-topic signal is a genuine conflict rather than an automatic
    # rejection. Keep it for a human decision.
    if direct_evidence and (abstract_negative or keywords_negative):
        return relevance_result(
            "manual_review", score,
            f"摘要或关键词同时命中核心主题与排除方向，需人工判断：{', '.join(negative[:6])}",
            positive, negative, livestock, review, group_hits,
        )
    if conditional_negative and not conditional_override:
        return relevance_result(
            "rejected", 0.0,
            f"涉及原则排除领域，且未命中允许保留的例外主题：{', '.join(conditional_negative[:6])}",
            positive, negative, livestock, review, group_hits,
        )
    if direct_evidence and (livestock or not REQUIRE_LIVESTOCK_CONTEXT):
        return relevance_result("accepted", score, f"命中直接主题证据：{', '.join(positive[:6])}", positive, negative, livestock, review, group_hits)
    if direct_evidence and REQUIRE_LIVESTOCK_CONTEXT:
        return relevance_result("manual_review", score, "符合知识库主题，但未识别到畜禽/兽医场景", positive, negative, livestock, review, group_hits)
    if abstract_negative or keywords_negative:
        return relevance_result("rejected", 0.0, f"未命中核心主题，且摘要或关键词命中排除方向：{', '.join(negative[:6])}", positive, negative, livestock, review, group_hits)
    if conditional_negative:
        return relevance_result("rejected", 0.0, f"未命中知识库收录主题，且涉及条件排除方向：{', '.join(conditional_negative[:6])}", positive, negative, livestock, review, group_hits)
    if review:
        return relevance_result("manual_review", 0.1, f"只命中宽泛检索词，不能自动下载：{', '.join(review[:6])}", positive, negative, livestock, review, group_hits)
    if broad_positive:
        return relevance_result(
            "manual_review",
            0.1,
            f"只命中宽泛相关词，不直接判为不相关：{', '.join(broad_positive[:6])}",
            positive,
            negative,
            livestock,
            review,
            group_hits,
        )
    return relevance_result("manual_review", 0.0, "标题、摘要和关键词中没有足够的直接主题证据", positive, negative, livestock, review, group_hits)


def _keep_reason_key(reason: object) -> str:
    """Return the precise 4.0 table category represented by a rule reason."""
    text = str(reason or "")
    if text.startswith("方法、结果、讨论或结论同时出现充分核心证据和排除方向"):
        return "core_exclusion_conflict"
    if text.startswith("全文只在 ") and "局部段落命中主题" in text:
        return "local_background"
    if text.startswith("相关主题仅在一个非方法/结果/讨论/结论段落出现"):
        return "background_rejected"
    if text.startswith("全文只命中宽泛相关词") or text.startswith("只命中宽泛相关词"):
        return "broad_manual"
    if text.startswith("标题命中强排除词"):
        return "title_exclusion"
    if text.startswith(("涉及原则排除领域", "未命中知识库收录主题，且涉及条件排除方向")):
        return "conditional_exclusion"
    if text.startswith("未命中核心主题，且摘要或关键词命中排除方向"):
        return "abstract_keyword_exclusion"
    return ""


def confirmed_keep_terms(knowledge_base: str, evidence_text: object, reason_key: str) -> list[str]:
    """Match only words explicitly marked ``保留`` in the matching 4.0 category."""
    rules = RELEVANCE_RULES.get(knowledge_base) or {}
    terms = (rules.get("confirmed_keep_by_reason") or {}).get(reason_key) or ()
    return matched_terms(normalize_title(evidence_text), terms)


def _apply_confirmed_keep(
    knowledge_base: str,
    classified: Dict,
    evidence_text: object,
) -> Dict:
    """Turn a precise client-confirmed keep word into a formal-library pass.

    This is deliberately keyed by the original reason.  A word such as
    ``vector`` therefore does not become a global inclusion word; it only
    changes the exact 4.0 category where the client marked it as 保留.
    """
    reason = str(classified.get("reason") or "")
    reason_key = _keep_reason_key(reason)
    retained_terms = confirmed_keep_terms(knowledge_base, evidence_text, reason_key)
    if not retained_terms:
        return classified
    retained = ", ".join(retained_terms[:6])
    return {
        **classified,
        "status": "accepted",
        "score": max(float(classified.get("score") or 0.0), 0.7),
        "reason": f"甲方确认词语保留，直接通过并保留在正式论文库：{retained}；原判定：{reason}",
        "confirmed_keep_to_library": True,
        "confirmed_keep_terms": retained_terms,
    }


def classify_relevance(knowledge_base: str, title: str = "", abstract: str = "", keywords: str = "") -> Dict:
    """Classify metadata and apply the 4.0 word-level direct-keep supplement."""
    classified = _classify_relevance(knowledge_base, title, abstract, keywords)
    return _apply_confirmed_keep(knowledge_base, classified, " ".join((title, abstract, keywords)))


def extract_pdf_fulltext(path: Path, prefix_pages: list[str] | None = None) -> Dict:
    """Extract the readable article body from all PDF pages, excluding references when possible."""
    empty = {
        "text": "",
        "focus_text": "",
        "total_pages": 0,
        "scanned_pages": 0,
        "extracted_pages": 0,
        "characters": 0,
        "coverage": 0.0,
        "quality": "ocr_required",
        "error": "PDF没有可提取的正文文字，可能需要OCR",
    }
    if PdfReader is None:
        return {**empty, "error": "pypdf未安装，无法读取PDF全文"}
    try:
        reader = PdfReader(str(path), strict=False)
        total_pages = len(reader.pages)
        page_limit = total_pages if FULLTEXT_MAX_PAGES <= 0 else min(total_pages, FULLTEXT_MAX_PAGES)
        parts = list((prefix_pages or [])[:page_limit])
        extracted_pages = sum(1 for value in parts if len(re.sub(r"\s+", "", value)) >= 40)
        for page in reader.pages[len(parts) : page_limit]:
            page_text = page.extract_text() or ""
            if len(re.sub(r"\s+", "", page_text)) >= 40:
                extracted_pages += 1
            parts.append(page_text)
            if sum(len(part) for part in parts) >= FULLTEXT_CHAR_LIMIT:
                break
        raw_text = "\n".join(parts)[:FULLTEXT_CHAR_LIMIT]
        text = _without_references(raw_text)
        characters = len(re.sub(r"\s+", "", text))
        scanned_pages = len(parts)
        coverage = round(extracted_pages / max(1, scanned_pages), 4)
        if characters < 1500 or coverage < 0.35:
            quality = "ocr_required"
            error = "全文可提取文字过少或文字页覆盖率不足，建议OCR"
        elif characters < FULLTEXT_MIN_CHARS or coverage < 0.60:
            quality = "partial"
            error = "全文提取不完整，自动结论需谨慎"
        else:
            quality = "complete"
            error = ""
        return {
            "text": text,
            "focus_text": _focus_section_text(text),
            "total_pages": total_pages,
            "scanned_pages": scanned_pages,
            "extracted_pages": extracted_pages,
            "characters": characters,
            "coverage": coverage,
            "quality": quality,
            "error": error,
        }
    except Exception as exc:
        return {**empty, "error": f"PDF全文提取失败：{exc}"}


def _classify_fulltext_relevance(
    knowledge_base: str,
    fulltext: Dict,
    title: str = "",
    abstract: str = "",
    keywords: str = "",
) -> Dict:
    """Classify whether the article's research core fits a knowledge base."""
    rules = RELEVANCE_RULES.get(knowledge_base)
    if not rules:
        return _fulltext_result("manual_review", 0.0, "未知知识库，无法分析全文", fulltext)
    if str(fulltext.get("quality") or "") == "ocr_required":
        return _fulltext_result("manual_review", 0.0, str(fulltext.get("error") or "全文需要OCR"), fulltext)

    metadata_result = classify_relevance(knowledge_base, title, abstract, keywords)
    main_chunks = _text_chunks(str(fulltext.get("text") or ""))
    focus_chunks = _text_chunks(str(fulltext.get("focus_text") or ""))
    main_core = [_core_evidence(chunk, rules) for chunk in main_chunks]
    focus_core = [_core_evidence(chunk, rules) for chunk in focus_chunks]
    core_chunks = [evidence for evidence in main_core if evidence["direct"]]
    focus_core_chunks = [evidence for evidence in focus_core if evidence["direct"]]
    normalized_text = normalize_title(str(fulltext.get("text") or ""))
    normalized_focus_text = normalize_title(str(fulltext.get("focus_text") or ""))
    active_negative_terms = _active_exclusion_terms(rules["negative"])
    negative = matched_terms(normalized_text, active_negative_terms)
    focus_negative_counts = _term_occurrences(normalized_focus_text, active_negative_terms)
    repeated_focus_negative = {term: count for term, count in focus_negative_counts.items() if count >= 2}
    review = matched_terms(normalized_text, rules.get("review") or ())
    broad_positive = matched_terms(normalized_text, rules.get("broad_positive") or ())
    positive = unique_values([term for evidence in core_chunks for term in evidence["positive"]])
    livestock = matched_terms(normalized_text, LIVESTOCK_TERMS)
    high_quality = str(fulltext.get("quality") or "") == "complete"
    direct_count = len(core_chunks)
    focus_count = len(focus_core_chunks)
    direct_evidence = direct_count >= 3 or (direct_count >= 2 and focus_count >= 1)
    score = min(1.0, 0.35 + direct_count * 0.12 + focus_count * 0.15 + (0.1 if livestock else 0.0)) if direct_count else 0.0
    evidence_text = ", ".join(positive[:8])

    title_negative = matched_terms(normalize_title(title), active_negative_terms)
    if title_negative:
        return _fulltext_result(
            "rejected",
            0.0,
            f"标题命中强排除词：{', '.join(title_negative[:6])}",
            fulltext,
            positive,
            negative,
            review,
        )

    # Exclusion terms elsewhere in the body may be comparisons or background.
    # When direct core evidence also exists, preserve the record for review
    # instead of rejecting it automatically.
    focus_negative = list(focus_negative_counts)
    if direct_evidence and focus_negative:
        return _fulltext_result(
            "manual_review",
            score,
            f"方法、结果、讨论或结论同时出现充分核心证据和排除方向，需人工判断；核心证据段落 {direct_count} 个，排除词：{', '.join(focus_negative[:6])}",
            fulltext,
            positive,
            negative,
            review,
        )
    if direct_evidence:
        return _fulltext_result(
            "accepted",
            score,
            f"全文多处命中直接主题证据，其中方法/结果/结论证据 {focus_count} 处：{evidence_text}",
            fulltext,
            positive,
            negative,
            review,
        )
    # Repeated exclusion evidence must occur in methods/results/discussion/
    # conclusions, and core evidence must be insufficient, before full text is
    # allowed to reject a paper on the exclusion direction.
    if high_quality and repeated_focus_negative:
        evidence = ", ".join(f"{term}×{count}" for term, count in list(repeated_focus_negative.items())[:6])
        return _fulltext_result(
            "rejected",
            0.0,
            f"方法、结果、讨论或结论中反复出现排除方向，且核心主题证据不足：{evidence}",
            fulltext,
            positive,
            negative,
            review,
        )
    if direct_count:
        if high_quality and direct_count == 1 and focus_count == 0:
            return _fulltext_result(
                "rejected",
                0.0,
                f"相关主题仅在一个非方法/结果/讨论/结论段落出现，判定为背景引用：{evidence_text}",
                fulltext,
                positive,
                negative,
                review,
            )
        return _fulltext_result(
            "manual_review",
            score,
            f"全文只在 {direct_count} 个局部段落命中主题，可能只是背景引用：{evidence_text}",
            fulltext,
            positive,
            negative,
            review,
        )
    if broad_positive:
        return _fulltext_result(
            "manual_review",
            max(float(metadata_result.get("score", 0.0)), 0.1),
            f"全文只命中宽泛相关词，不直接判为不相关：{', '.join(broad_positive[:6])}",
            fulltext,
            positive,
            negative,
            review,
        )
    if high_quality and review:
        return _fulltext_result(
            "rejected",
            0.0,
            f"全文仅涉及宽泛方法词，未发现知识库核心研究证据：{', '.join(review[:6])}",
            fulltext,
            positive,
            negative,
            review,
        )
    if high_quality:
        return _fulltext_result(
            "rejected",
            0.0,
            "已扫描可提取全文，未在正文方法、结果或结论中发现知识库核心研究证据",
            fulltext,
            positive,
            negative,
            review,
        )
    return _fulltext_result(
        "manual_review",
        metadata_result.get("score", 0.0),
        "全文提取不完整且没有足够的直接主题证据，继续人工复核",
        fulltext,
        positive,
        negative,
        review,
    )


def classify_fulltext_relevance(
    knowledge_base: str,
    fulltext: Dict,
    title: str = "",
    abstract: str = "",
    keywords: str = "",
) -> Dict:
    """Apply the full-text rule, then the client's word-level direct keeps.

    A 4.0 word marked ``保留`` is a supplemental, reason-scoped exception.  It
    passes the paper into the formal library; it does not expand the knowledge
    base globally or override an actual PDF identity mismatch.
    """
    classified = _classify_fulltext_relevance(knowledge_base, fulltext, title, abstract, keywords)
    rules = RELEVANCE_RULES.get(knowledge_base) or {}
    evidence_text = normalize_title(" ".join((
        title,
        abstract,
        keywords,
        str(fulltext.get("text") or ""),
    )))
    reason = str(classified.get("reason") or "")

    # The reason-level “完整正文未发现核心证据” row is intentionally kept as
    # manual review.  The user's current instruction promotes explicit *word*
    # rows marked 保留, not every 4.0 summary-row decision.
    if str(classified.get("status") or "") == "rejected" and (
        rules.get("confirmed_keep_no_core_evidence")
        and reason == "已扫描可提取全文，未在正文方法、结果或结论中发现知识库核心研究证据"
    ):
        return {
            **classified,
            "status": "manual_review",
            "score": max(float(classified.get("score") or 0.0), 0.1),
            "reason": f"甲方确认保留，转人工复核：完整正文未发现核心证据；原判定：{reason}",
        }
    return _apply_confirmed_keep(knowledge_base, classified, evidence_text)


def _without_references(text: str) -> str:
    matches = list(re.finditer(r"(?im)^\s*(?:references|bibliography|参考文献)\s*$", text))
    for match in matches:
        if match.start() >= len(text) * 0.45:
            return text[: match.start()]
    return text


def _focus_section_text(text: str) -> str:
    focus_headings = re.compile(
        r"^(?:materials?\s+and\s+methods?|methods?|methodology|results?|discussion|conclusions?|"
        r"experimental(?:\s+section)?|实验(?:方法|结果)?|材料与方法|方法|结果|讨论|结论)$",
        re.IGNORECASE,
    )
    other_headings = re.compile(
        r"^(?:abstract|introduction|background|acknowledg(?:e)?ments?|supplementary|摘要|引言|背景|致谢)$",
        re.IGNORECASE,
    )
    selected = []
    in_focus = False
    for raw_line in text.splitlines():
        line = re.sub(r"^[\d.、\s]+", "", raw_line.strip())
        heading = normalize_title(line)
        if 1 <= len(heading) <= 40 and focus_headings.fullmatch(heading):
            in_focus = True
            continue
        if 1 <= len(heading) <= 40 and other_headings.fullmatch(heading):
            in_focus = False
            continue
        if in_focus:
            selected.append(raw_line)
    return "\n".join(selected)


def _text_chunks(text: str, size: int = 1200, overlap: int = 200) -> list[str]:
    normalized = re.sub(r"\s+", " ", text).strip()
    if not normalized:
        return []
    chunks = []
    step = max(1, size - overlap)
    for start in range(0, len(normalized), step):
        chunk = normalized[start : start + size]
        if len(chunk) >= 120:
            chunks.append(normalize_title(chunk))
    return chunks


def _core_evidence(chunk: str, rules: Dict) -> Dict:
    strong = matched_terms(chunk, rules["strong_positive"])
    document_positive = matched_terms(chunk, rules.get("document_positive") or ())
    group_hits = [matched_terms(chunk, group) for group in rules["required_groups"]]
    grouped = bool(group_hits) and all(group_hits)
    positive = unique_values(strong + document_positive + [term for hits in group_hits for term in hits])
    return {"direct": bool(strong) or bool(document_positive) or grouped, "positive": positive}


def _fulltext_result(status: str, score: float, reason: str, fulltext: Dict, positive=None, negative=None, review=None) -> Dict:
    return {
        "status": status,
        "score": round(float(score), 4),
        "reason": reason,
        "positive_terms": positive or [],
        "negative_terms": negative or [],
        "review_terms": review or [],
        "fulltext_quality": str(fulltext.get("quality") or "ocr_required"),
        "fulltext_pages": int(fulltext.get("total_pages") or 0),
        "fulltext_scanned_pages": int(fulltext.get("scanned_pages") or 0),
        "fulltext_extracted_pages": int(fulltext.get("extracted_pages") or 0),
        "fulltext_characters": int(fulltext.get("characters") or 0),
        "fulltext_coverage": float(fulltext.get("coverage") or 0.0),
    }


def precheck_paper(paper: Dict, knowledge_base: str, store) -> Dict:
    doi = normalize_doi(paper.get("doi") or "")
    online = _online_record(store, doi) if doi else {}
    source_title = str(paper.get("source_title") or "").strip()
    canonical_title = str(online.get("title") or "").strip()
    canonical_abstract = str(online.get("abstract") or "").strip()
    canonical_keywords = str(online.get("keywords") or "").strip()
    source_abstract = str(paper.get("source_abstract") or "").strip()
    source_keywords = str(paper.get("source_keywords") or "").strip()
    title = source_title or canonical_title
    abstract = source_abstract or canonical_abstract
    keywords = source_keywords or canonical_keywords
    completeness = metadata_completeness(title, abstract, keywords)
    common = {
        "canonical_title": canonical_title,
        "canonical_abstract": canonical_abstract,
        "canonical_keywords": canonical_keywords,
        "metadata_status": completeness,
        "metadata_source": "CSV + DOI在线元数据" if online else "CSV原始元数据",
        "rule_version": RULE_VERSION,
        "metadata": online,
    }
    similarity = title_similarity(source_title, canonical_title) if source_title and canonical_title else None

    if source_title and canonical_title and similarity is not None and similarity < TITLE_REVIEW_THRESHOLD:
        return {
            **common,
            "status": "metadata_mismatch",
            "reason": "原始标题与 DOI 官方标题明显不一致",
            "title_similarity": similarity,
            "relevance_score": 0.0,
        }
    if source_title and canonical_title and similarity is not None and similarity < TITLE_ACCEPT_THRESHOLD:
        return {
            **common,
            "status": "manual_review",
            "reason": "原始标题与 DOI 官方标题相似度处于人工复核区间",
            "title_similarity": similarity,
            "relevance_score": 0.0,
        }

    if not title:
        return {
            **common,
            "status": "manual_review",
            "reason": "DOI在线元数据和原始CSV都没有标题，无法自动判定",
            "title_similarity": similarity,
            "relevance_score": 0.0,
        }
    relevance = classify_relevance(knowledge_base, title, abstract, keywords)
    return {
        **common,
        "status": relevance["status"],
        "reason": relevance["reason"],
        "title_similarity": similarity,
        "relevance_score": relevance["score"],
    }


def validate_pdf_identity(
    path: Path,
    expected_doi: str,
    canonical_title: str = "",
    pdf_text: str = "",
    pdf_record: Dict | None = None,
    foreign_title_lookup=None,
) -> Dict:
    """Validate identity conservatively, avoiding reference/table DOI false positives."""
    expected = normalize_doi(expected_doi).lower()
    text = pdf_text or extract_pdf_text(path, pages=3, limit=30000)
    detected = unique_dois(text)
    pdf_record = pdf_record if pdf_record is not None else _pdf_record(path)
    pdf_title = str(pdf_record.get("title") or "")
    similarity = title_similarity(pdf_title, canonical_title) if pdf_title and canonical_title else None

    if expected and any(_doi_matches_expected(doi, expected) for doi in detected):
        return identity_result("passed", "PDF包含预期 DOI（已兼容换行和表格/补充材料后缀）", detected, pdf_title, similarity)
    if expected and _expected_pii_present(text[:9000], expected):
        return identity_result("passed", "PDF首页 PII 与预期 DOI 对应", detected, pdf_title, similarity)
    if similarity is not None and similarity >= PDF_TITLE_ACCEPT_THRESHOLD:
        return identity_result("passed", "PDF首页标题与预期 DOI 的官方标题一致", detected, pdf_title, similarity)

    # Only a first-page DOI B plus DOI B's official title is strong enough to
    # identify a wrong paper.  A low extracted-title similarity is never a
    # negative identity proof, because PDF title extraction often picks a body
    # sentence, acknowledgement, table or reference instead of the title.
    if expected and foreign_title_lookup:
        front = normalize_title(text[:9000])
        expected_title = normalize_title(canonical_title)
        expected_title_on_front = bool(expected_title and len(expected_title) >= 24 and expected_title in front)
        for foreign_doi in _explicit_first_page_dois(text):
            if _doi_matches_expected(foreign_doi, expected):
                return identity_result("passed", "PDF首页 DOI 是预期 DOI 的变体", detected, pdf_title, similarity)
            foreign_title = str(foreign_title_lookup(foreign_doi) or "").strip()
            foreign_title_norm = normalize_title(foreign_title)
            foreign_similarity = title_similarity(pdf_title, foreign_title) if pdf_title and foreign_title else None
            foreign_title_on_front = bool(
                foreign_title_norm and len(foreign_title_norm) >= 24 and foreign_title_norm in front
            ) or bool(foreign_similarity is not None and foreign_similarity >= PDF_TITLE_ACCEPT_THRESHOLD)
            if foreign_title_on_front and not expected_title_on_front:
                return identity_result(
                    "mismatch",
                    "PDF首页明确写有 DOI B，且标题与 DOI B 的官方标题一致",
                    detected,
                    pdf_title,
                    similarity,
                )
    return identity_result(
        "unverified",
        "没有“首页 DOI B + DOI B 官方标题”两项不匹配证据；保留正式目录并标记身份待验证",
        detected,
        pdf_title,
        similarity,
    )


def validate_ocr_identity(current: Dict, expected_doi: str, canonical_title: str, first_pages_text: str) -> Dict:
    """Use OCR of the first pages to strengthen, but never weaken, PDF identity evidence."""
    if current.get("status") in {"passed", "mismatch"}:
        return current
    expected = normalize_doi(expected_doi).lower()
    detected = unique_dois(first_pages_text)
    if expected and any(_doi_matches_expected(doi, expected) for doi in detected):
        return identity_result(
            "passed",
            "OCR 首页文字包含预期 DOI",
            detected,
            current.get("pdf_title") or "",
            current.get("title_similarity"),
        )

    normalized_title = normalize_title(canonical_title)
    normalized_first_pages = normalize_title(first_pages_text[:30000])
    if len(normalized_title) >= 24 and normalized_title in normalized_first_pages:
        return identity_result(
            "passed",
            "OCR 首页标题与 DOI 官方标题一致",
            detected,
            canonical_title,
            1.0,
        )
    return current


def pdf_parser_available() -> bool:
    """Return whether PDF text/title extraction is available in this Python runtime."""
    return PdfReader is not None


def extract_pdf_text(path: Path, pages: int = 3, limit: int = 30000) -> str:
    if PdfReader is None:
        return ""
    try:
        reader = PdfReader(str(path), strict=False)
        parts = []
        for page in reader.pages[: max(1, pages)]:
            parts.append(page.extract_text() or "")
            if sum(len(part) for part in parts) >= limit:
                break
        return "\n".join(parts)[:limit]
    except Exception:
        return ""


def unique_dois(text: str) -> list[str]:
    # DOI strings are frequently split across a PDF line break.
    text = re.sub(r"(?<=\S)[\r\n\t ]+(?=\S)", "", text or "")
    seen, values = set(), []
    for match in DOI_PATTERN.finditer(text or ""):
        doi = normalize_doi(match.group(0).rstrip(".,;:)]}"))
        key = doi.lower()
        if doi and key not in seen:
            seen.add(key)
            values.append(doi)
    return values


def _doi_matches_expected(candidate: str, expected: str) -> bool:
    """Whether a DOI occurrence is just a display/table/supplement variant."""
    candidate = normalize_doi(candidate).lower().strip()
    expected = normalize_doi(expected).lower().strip()
    if not candidate or not expected:
        return False
    if candidate == expected:
        return True
    strip_suffix = lambda value: re.sub(r"\.(?:t|table|tbl|fig|f|s|supp|suppl)\d+[a-z0-9_-]*$", "", value)
    return strip_suffix(candidate) == strip_suffix(expected)


def _expected_pii_present(text: str, expected: str) -> bool:
    """Recognise Elsevier ``PII: S...`` labels for DOI 10.1016/... ."""
    if not expected.startswith("10.1016/"):
        return False
    pii = expected.split("/", 1)[1]
    compact = re.sub(r"[^a-z0-9]", "", pii.lower())
    if len(compact) < 8:
        return False
    for match in re.finditer(r"(?:pii\s*[:#]?\s*)?([a-z]\d{4}-\d{4}\(\d{2}\)\d{3,6}-?\d)", text or "", re.I):
        if re.sub(r"[^a-z0-9]", "", match.group(1).lower()) == compact:
            return True
    return False


def _explicit_first_page_dois(text: str) -> list[str]:
    """Return DOI candidates near a DOI marker on the PDF first/title page."""
    prefix = text[:9000]
    values = []
    for match in DOI_PATTERN.finditer(prefix):
        context = prefix[max(0, match.start() - 90) : min(len(prefix), match.end() + 90)].lower()
        if "doi" not in context:
            continue
        doi = normalize_doi(match.group(0).rstrip(".,;:)]}"))
        if doi and doi.lower() not in {value.lower() for value in values}:
            values.append(doi)
    return values


def matched_terms(text: str, terms: Iterable[str]) -> list[str]:
    return [term for term in terms if _term_matches(text, term)]


def _active_exclusion_terms(terms: Iterable[str]) -> tuple[str, ...]:
    neutral = {normalize_title(term) for term in CLIENT_NEUTRAL_EXCLUSION_TERMS}
    return tuple(term for term in terms if normalize_title(term) not in neutral)


def _term_matches(text: str, term: str) -> bool:
    normalized_term = normalize_title(term)
    if not normalized_term:
        return False
    # Prevent short client acronyms such as AIV, NDV and RPA from matching
    # inside unrelated longer English words.
    if re.fullmatch(r"[a-z0-9]+", normalized_term) and len(normalized_term) <= 5:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(normalized_term)}(?![a-z0-9])", text))
    return normalized_term in text


def _term_occurrences(text: str, terms: Iterable[str]) -> Dict[str, int]:
    """Count normalized exclusion phrases in a normalized article section."""
    counts = {}
    for term in terms:
        normalized_term = normalize_title(term)
        if normalized_term:
            count = text.count(normalized_term)
            if count:
                counts[term] = count
    return counts


def unique_values(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(values))


def metadata_completeness(title: str, abstract: str, keywords: str) -> str:
    if title and abstract and keywords:
        return "complete"
    if title and (abstract or keywords):
        return "partial"
    if title:
        return "title_doi_only"
    return "doi_only"


def relevance_result(status, score, reason, positive, negative, livestock, review, group_hits) -> Dict:
    return {
        "status": status,
        "score": round(score, 3),
        "reason": reason,
        "positive_terms": positive,
        "negative_terms": negative,
        "livestock_terms": livestock,
        "review_terms": review,
        "required_group_hits": group_hits,
    }


def result(status: str, score: float, reason: str) -> Dict:
    return {"status": status, "score": score, "reason": reason, "positive_terms": [], "negative_terms": [], "livestock_terms": [], "review_terms": [], "required_group_hits": []}


def identity_result(status: str, reason: str, dois: list[str], title: str, similarity) -> Dict:
    return {
        "status": status,
        "reason": reason,
        "detected_dois": dois,
        "pdf_title": title,
        "title_similarity": similarity,
    }
