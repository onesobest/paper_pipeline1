import unittest

from paper_web.quality import classify_fulltext_relevance, classify_relevance, title_similarity


class QualityRulesTests(unittest.TestCase):
    def test_title_similarity_matches_normalized_titles(self):
        self.assertGreater(title_similarity("An ELISA-based test", "An ELISA based test"), 0.95)

    def test_antigen_antibody_direct_topic_is_accepted(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Development of an ELISA for porcine antibody detection",
        )
        self.assertEqual(result["status"], "accepted")

    def test_pathogen_epidemiology_is_in_document_scope(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Molecular epidemiology and pathogen typing in poultry",
        )
        self.assertEqual(result["status"], "accepted")

    def test_antigen_structure_and_antibody_function_are_in_document_scope(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Antigen structure, antibody function and epitope mapping",
        )
        self.assertEqual(result["status"], "accepted")

    def test_antibody_preparation_is_in_document_scope(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Recombinant protein expression and antibody preparation",
        )
        self.assertEqual(result["status"], "accepted")

    def test_mycotoxin_and_drug_residue_are_in_document_scope(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Mycotoxin and veterinary drug residue detection in food",
        )
        self.assertEqual(result["status"], "accepted")

    def test_client_pathogen_term_is_positive_without_full_and_clause(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Genomic characterization of PRRSV isolates",
        )
        self.assertEqual(result["status"], "accepted")

    def test_client_ai_antigen_design_term_is_positive(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Immunoinformatics for AI-driven antigen design",
        )
        self.assertEqual(result["status"], "accepted")

    def test_client_ai_antigen_design_overrides_general_human_medicine_gate(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "AI-driven antigen design for a human cancer vaccine",
        )
        self.assertEqual(result["status"], "accepted")

    def test_client_sample_pretreatment_term_is_positive(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Magnetic bead method for sample pretreatment",
        )
        self.assertEqual(result["status"], "accepted")

    def test_client_specific_residue_term_is_positive(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Rapid screening of ractopamine residues",
        )
        self.assertEqual(result["status"], "accepted")

    def test_short_pathogen_acronym_does_not_match_inside_word(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "A naive approach to cellular metabolism",
        )
        self.assertEqual(result["status"], "manual_review")

    def test_western_blot_is_in_document_scope(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Western blot analysis of a veterinary pathogen",
        )
        self.assertEqual(result["status"], "accepted")

    def test_therapeutic_antibody_drug_is_excluded(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Development of a therapeutic antibody drug for cancer treatment",
        )
        self.assertEqual(result["status"], "rejected")

    def test_non_detection_human_medicine_is_excluded(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Clinical pathogenesis of carcinoma in human patients",
        )
        self.assertEqual(result["status"], "rejected")

    def test_human_detection_study_is_in_document_scope(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Clinical biomarker detection assay in human patients",
        )
        self.assertEqual(result["status"], "accepted")

    def test_human_case_report_is_excluded_even_when_pcr_is_mentioned(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "PCR diagnosis in a human clinical case report",
        )
        self.assertEqual(result["status"], "rejected")
        self.assertIn("病例研究", result["reason"])

    def test_human_sequencing_only_study_is_excluded(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Whole genome sequencing of cancer patients",
        )
        self.assertEqual(result["status"], "rejected")
        self.assertIn("测序或生物标志物", result["reason"])

    def test_human_biomarker_only_study_is_excluded(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Prognostic biomarkers in human carcinoma patients",
        )
        self.assertEqual(result["status"], "rejected")

    def test_human_pcr_method_study_is_retained(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Development and validation of a PCR detection method in human patients",
        )
        self.assertEqual(result["status"], "accepted")

    def test_environmental_analysis_is_rejected(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Mass spectrometry for soil pollution monitoring",
        )
        self.assertEqual(result["status"], "rejected")

    def test_plain_expression_vector_is_in_expanded_vaccine_scope(self):
        result = classify_relevance(
            "vaccine_vector",
            "Optimization of a recombinant protein expression vector",
        )
        self.assertEqual(result["status"], "accepted")

    def test_client_host_expression_term_is_positive(self):
        result = classify_relevance(
            "vaccine_vector",
            "Optimization of CHO cell expression",
        )
        self.assertEqual(result["status"], "accepted")

    def test_gene_therapy_vector_is_in_expanded_vaccine_scope(self):
        result = classify_relevance(
            "vaccine_vector",
            "Development of a gene therapy vector for cancer treatment",
        )
        self.assertEqual(result["status"], "accepted")

    def test_vaccine_antigen_immunogenicity_is_in_expanded_vaccine_scope(self):
        result = classify_relevance(
            "vaccine_vector",
            "Design and immunogenicity evaluation of a recombinant vaccine antigen",
        )
        self.assertEqual(result["status"], "accepted")

    def test_recombinant_protein_preparation_is_in_expanded_vaccine_scope(self):
        result = classify_relevance(
            "vaccine_vector",
            "Recombinant protein production and purification in an expression system",
        )
        self.assertEqual(result["status"], "accepted")

    def test_recombinant_plasmid_is_in_expanded_vaccine_scope(self):
        result = classify_relevance(
            "vaccine_vector",
            "Construction and characterization of a recombinant plasmid",
        )
        self.assertEqual(result["status"], "accepted")

    def test_vaccine_delivery_vector_is_accepted(self):
        result = classify_relevance(
            "vaccine_vector",
            "Adenoviral vector vaccine delivery in poultry",
        )
        self.assertEqual(result["status"], "accepted")

    def test_adjuvant_and_nanomaterial_are_in_document_scope(self):
        result = classify_relevance(
            "vaccine_vector",
            "A nanomaterial adjuvant for a novel human vaccine",
        )
        self.assertEqual(result["status"], "accepted")

    def test_client_retained_metabolic_engineering_title_is_accepted(self):
        result = classify_relevance(
            "vaccine_vector",
            "Metabolic engineering of an expression system for a microbial cell factory",
        )
        self.assertEqual(result["status"], "accepted")
        self.assertTrue(result["confirmed_keep_to_library"])

    def test_plant_expression_research_is_excluded_from_vaccine_library(self):
        result = classify_relevance(
            "vaccine_vector",
            "Recombinant protein expression in plant molecular biology",
        )
        self.assertEqual(result["status"], "rejected")

    def test_client_retained_petrochemical_term_is_accepted(self):
        result = classify_relevance(
            "vaccine_vector",
            "Recombinant protein expression for a petrochemical process",
        )
        self.assertEqual(result["status"], "accepted")
        self.assertTrue(result["confirmed_keep_to_library"])

    def test_material_characterization_is_allowed_for_nanoadjuvant(self):
        result = classify_relevance(
            "vaccine_vector",
            "Material characterization of a nanoparticle vaccine adjuvant",
        )
        self.assertEqual(result["status"], "accepted")

    def test_material_characterization_is_not_an_exclusion_by_itself(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Material characterization of a polymer film",
        )
        self.assertNotEqual(result["status"], "rejected")
        self.assertNotIn("material characterization", result["negative_terms"])

    def test_pcr_is_in_document_scope(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "PCR and mass spectrometry methods for sample analysis",
        )
        self.assertEqual(result["status"], "accepted")

    def test_environmental_immunodetection_is_in_document_scope(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "ELISA detection of antibodies during a soil pollution study",
        )
        self.assertEqual(result["status"], "accepted")
        self.assertIn("soil pollution", result["negative_terms"])

    def test_environmental_abstract_does_not_override_core_topic(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Development of an ELISA antibody assay",
            "The assay was evaluated during a soil pollution study.",
        )
        self.assertEqual(result["status"], "accepted")
        self.assertIn("soil pollution", result["negative_terms"])

    def test_abstract_exclusion_without_core_topic_is_rejected(self):
        result = classify_relevance(
            "antigen_antibody_detection",
            "Environmental monitoring study",
            "We measured contaminants associated with soil pollution.",
        )
        self.assertEqual(result["status"], "rejected")

    def test_fulltext_environmental_direction_does_not_override_core_evidence(self):
        text = " ".join([
            "Methods: an ELISA immunoassay was used for antibody detection.",
            "Results: antibody detection was sensitive in this soil pollution study.",
            "Conclusion: the ELISA assay detected antibodies.",
        ] * 20)
        result = classify_fulltext_relevance(
            "antigen_antibody_detection",
            fulltext_record(text),
        )
        self.assertEqual(result["status"], "accepted")

    def test_repeated_focus_exclusion_without_core_evidence_is_rejected(self):
        text = " ".join([
            "Methods: geological samples were collected.",
            "Results: geological minerals were quantified.",
        ] * 20)
        result = classify_fulltext_relevance(
            "antigen_antibody_detection",
            fulltext_record(text),
        )
        self.assertEqual(result["status"], "rejected")
        self.assertIn("反复出现排除方向", result["reason"])

    def test_single_background_exclusion_does_not_override_core_fulltext(self):
        background = "Material characterization sometimes uses other analytical methods. "
        focus = " ".join([
            "Methods: we developed an ELISA immunoassay for antibody detection.",
            "Results: the antibody detection assay was sensitive.",
            "Conclusion: this serological diagnostic assay detects the antibody.",
        ] * 12)
        record = fulltext_record(background + focus)
        record["focus_text"] = focus
        result = classify_fulltext_relevance("antigen_antibody_detection", record)
        self.assertEqual(result["status"], "accepted")

    def test_grouped_vaccine_and_delivery_terms_are_accepted(self):
        result = classify_relevance(
            "vaccine_vector",
            "A nanoparticle delivery platform for a poultry vaccine",
        )
        self.assertEqual(result["status"], "accepted")

    def test_fulltext_repeated_direct_detection_evidence_is_accepted(self):
        text = " ".join([
            "Methods: we developed an ELISA immunoassay for antibody detection in porcine serum.",
            "Results: the antibody detection assay showed high diagnostic sensitivity.",
            "Conclusion: this serological diagnostic immunoassay detects the target antibody.",
        ] * 12)
        result = classify_fulltext_relevance(
            "antigen_antibody_detection",
            fulltext_record(text),
            "A veterinary diagnostic study",
        )
        self.assertEqual(result["status"], "accepted")
        self.assertGreater(result["score"], 0.5)

    def test_fulltext_only_analytical_chemistry_is_rejected(self):
        text = " ".join([
            "Samples were analyzed by liquid chromatography and mass spectrometry.",
            "Chromatography separation and mass spectrometry quantification were optimized.",
        ] * 80)
        result = classify_fulltext_relevance(
            "antigen_antibody_detection",
            fulltext_record(text),
            "Analytical determination of environmental residues",
        )
        self.assertEqual(result["status"], "rejected")
        self.assertIn("全文", result["reason"])

    def test_fulltext_no_core_evidence_is_retained_for_vaccine_review(self):
        text = " ".join(["This study examines cell metabolism and enzyme activity in cultured cells."] * 150)
        result = classify_fulltext_relevance("vaccine_vector", fulltext_record(text), "Cell metabolism")
        self.assertEqual(result["status"], "manual_review")
        self.assertIn("甲方确认保留", result["reason"])

    def test_unconfirmed_background_term_keeps_original_manual_review(self):
        background = "Molecular docking has been reported previously. "
        unrelated = "This work characterizes cellular metabolism and enzyme kinetics. " * 160
        record = fulltext_record(background + unrelated)
        record["focus_text"] = unrelated

        result = classify_fulltext_relevance("antigen_antibody_detection", record)

        self.assertEqual(result["status"], "manual_review")
        self.assertNotIn("默认删除", result["reason"])

    def test_confirmed_background_term_is_directly_accepted(self):
        background = "Protein expression has been reported previously. "
        unrelated = "This work characterizes cellular metabolism and enzyme kinetics. " * 160
        record = fulltext_record(background + unrelated)
        record["focus_text"] = unrelated

        result = classify_fulltext_relevance("vaccine_vector", record)

        self.assertEqual(result["status"], "accepted")
        self.assertTrue(result["confirmed_keep_to_library"])

    def test_unconfirmed_background_term_is_not_retained(self):
        background = "Protein expression has been reported previously. "
        unrelated = "This work characterizes cellular metabolism and enzyme kinetics. " * 160
        record = fulltext_record(background + unrelated)
        record["focus_text"] = unrelated
        result = classify_fulltext_relevance("antigen_antibody_detection", record)
        self.assertEqual(result["status"], "rejected")
        self.assertNotIn("甲方确认保留", result["reason"])

    def test_antigen_confirmed_local_term_is_directly_accepted(self):
        background = "Sample Pretreatment has been reported previously. "
        unrelated = "This work characterizes cellular metabolism and enzyme kinetics. " * 160
        record = fulltext_record(background + unrelated)
        record["focus_text"] = unrelated

        result = classify_fulltext_relevance("antigen_antibody_detection", record)

        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["confirmed_keep_terms"], ["sample pretreatment"])

    def test_antigen_confirmed_broad_word_is_directly_accepted(self):
        result = classify_relevance("antigen_antibody_detection", "Vector construction study")
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["confirmed_keep_terms"], ["vector"])

    def test_confirmed_title_exclusion_term_is_directly_accepted(self):
        text = "This study examines cellular metabolism and enzyme kinetics. " * 150
        result = classify_fulltext_relevance(
            "vaccine_vector",
            fulltext_record(text),
            "Cell factory engineering for microbial production",
        )

        self.assertEqual(result["status"], "accepted")
        self.assertTrue(result["confirmed_keep_to_library"])

    def test_unconfirmed_title_exclusion_term_remains_rejected(self):
        text = "This study examines plant cells and enzyme kinetics. " * 150
        result = classify_fulltext_relevance(
            "vaccine_vector",
            fulltext_record(text),
            "Plant disease resistance engineering",
        )

        self.assertEqual(result["status"], "rejected")

    def test_partial_fulltext_with_broad_term_is_not_rejected(self):
        record = fulltext_record(
            "Background: PCR has been reported previously. "
            + "This page contains only a small fragment of the article. " * 60,
            quality="partial",
        )
        record["focus_text"] = "This page contains only a small fragment of the article. " * 60
        result = classify_fulltext_relevance("antigen_antibody_detection", record)
        self.assertEqual(result["status"], "manual_review")

    def test_partial_fulltext_with_exclusion_terms_is_not_rejected_from_pdf_alone(self):
        text = "Methods: geological mineral analysis was performed. " * 80
        result = classify_fulltext_relevance(
            "antigen_antibody_detection",
            fulltext_record(text, quality="partial"),
        )
        self.assertEqual(result["status"], "manual_review")

    def test_low_text_coverage_requires_ocr(self):
        record = fulltext_record("scanned image", quality="ocr_required")
        record.update({"characters": 12, "coverage": 0.0, "extracted_pages": 0})
        result = classify_fulltext_relevance("vaccine_vector", record)
        self.assertEqual(result["status"], "manual_review")
        self.assertEqual(result["fulltext_quality"], "ocr_required")


def fulltext_record(text, quality="complete"):
    return {
        "text": text,
        "focus_text": text,
        "total_pages": 10,
        "scanned_pages": 10,
        "extracted_pages": 10,
        "characters": len(text),
        "coverage": 1.0,
        "quality": quality,
        "error": "",
    }


if __name__ == "__main__":
    unittest.main()
