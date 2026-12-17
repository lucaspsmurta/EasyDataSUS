import unittest

from backend.evaluation.accuracy import question_trace


class ExperimentTraceTests(unittest.TestCase):
    def test_catalog_questions_and_complete_results_are_preserved(self):
        rows = [['SP', 0], ['RJ', None]] * 10
        trace = question_trace(
            {'question': 'Conte registros no período disponível.', 'original_question': 'Quantos registros?'},
            {'data': rows, 'columns': ['uf', 'total'], 'insight': 'Resposta.', 'interpretation_mode': 'llm_grounded'},
        )
        self.assertEqual(trace['original_question'], 'Quantos registros?')
        self.assertEqual(trace['refined_question'], trace['executed_question'])
        self.assertEqual(trace['clickhouse_result'], rows)
        self.assertEqual(trace['interpreted_response'], 'Resposta.')

    def test_no_original_is_invented_and_errors_are_not_database_rows(self):
        trace = question_trace({'question': 'Pergunta'}, {'data': {'error': 'SQL inválido'}, 'insight': 'Falha.'})
        self.assertIsNone(trace['original_question'])
        self.assertIsNone(trace['refined_question'])
        self.assertIsNone(trace['clickhouse_result'])

    def test_empty_result_is_distinct_from_no_execution(self):
        trace = question_trace({'question': 'Pergunta', 'original_question': 'Pergunta'}, {'data': []})
        self.assertEqual(trace['clickhouse_result'], [])
        self.assertIsNone(trace['refined_question'])


if __name__ == '__main__':
    unittest.main()
