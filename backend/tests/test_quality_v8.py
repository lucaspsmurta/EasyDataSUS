import unittest
from backend.evaluation.question_quality import (
    OBSERVATIONS, validate_facts, relevant_metadata, presentation_only, support_choices,
)


class QualityV8Tests(unittest.TestCase):
    def test_case_only_difference_recovers_source(self):
        facts = {k: '' for k in OBSERVATIONS['formulation']}
        facts['ties'] = 'inclua todos os empates'
        result = validate_facts({'facts': facts}, {'question': 'Inclua todos os empates.', 'context': ''})
        self.assertEqual(result['ties'], 'Inclua todos os empates')
        facts['ties'] = 'Inclua somente um empate'
        with self.assertRaises(ValueError):
            validate_facts({'facts': facts}, {'question': 'Inclua todos os empates.', 'context': ''})

    def test_metadata_selection_keeps_cross_domain_and_uncertain_cases(self):
        meta = {'datasets': [{'nome_curto': k} for k in ['covid-19-vacinacao', 'atencao-basica', 'leitos']],
                'relationships': {'relationships': [{'source_dataset': 'covid-19-vacinacao', 'target_dataset': 'atencao-basica'}]}}
        selected = relevant_metadata({'question': 'Compare vacinação e UBS por estado'}, meta)
        self.assertEqual(len(selected['datasets']), 2)
        self.assertEqual(len(selected['relationships']['relationships']), 1)
        self.assertIs(relevant_metadata({'question': 'Quantos registros existem?'}, meta), meta)

    def test_presentation_does_not_require_a_database_column(self):
        self.assertTrue(presentation_only('- Retorne somente estas colunas, nesta ordem: uf,total.'))
        self.assertFalse(presentation_only('Retorne somente UFs com mais de 10 leitos.'))
        mapping = [{'requirement': 'Conte registros', 'fields': ['field:a:ID']},
                   {'requirement': 'Saída:', 'fields': []}]
        self.assertIn(('pass', 'none'), support_choices('data_availability', mapping, {}))
        mapping.append({'requirement': 'Filtre a população', 'fields': []})
        self.assertNotIn(('pass', 'none'), support_choices('data_availability', mapping, {}))
