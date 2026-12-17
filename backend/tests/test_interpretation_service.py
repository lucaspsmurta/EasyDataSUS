import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from services.interpretation_service import _fallback_interpretation, interpret_result


class InterpretationServiceTests(unittest.TestCase):
    def test_prompt_preserves_columns_context_and_refinement(self):
        llm = MagicMock()
        llm.generate.return_value = 'No RJ, foram contadas 10 pessoas no período solicitado.'
        with patch('services.interpretation_service.get_llm', return_value=llm), patch(
            'services.interpretation_service._get_dataset_context', return_value='Contexto das duas bases'
        ):
            interpret_result('Pessoas distintas no RJ em janeiro de 2026', [('RJ', 10)],
                             columns=['uf', 'pessoas'], original_question='Quantos foram vacinados?',
                             confirmed_clarifications=['Pessoas distintas; RJ; janeiro de 2026'])
        prompt = llm.generate.call_args.args[0]
        self.assertIn('"colunas_na_ordem_dos_valores": ["uf", "pessoas"]', prompt)
        self.assertIn('Quantos foram vacinados?', prompt)
        self.assertIn('Pessoas distintas; RJ; janeiro de 2026', prompt)
        self.assertIn('Contexto das duas bases', prompt)
        self.assertIn('"amostra_parcial": false', prompt)

    def test_partial_table_is_explicit_and_not_all_sent(self):
        llm = MagicMock()
        llm.generate.return_value = 'Resumo.'
        rows = [(f'categoria_{i}', i) for i in range(12)]
        with patch('services.interpretation_service.get_llm', return_value=llm):
            interpret_result('Mostre a distribuição', rows, columns=['categoria', 'total'])
        prompt = llm.generate.call_args.args[0]
        self.assertIn('"total_linhas": 12', prompt)
        self.assertIn('"linhas_exibidas": 10', prompt)
        self.assertIn('"amostra_parcial": true', prompt)
        self.assertNotIn('categoria_11', prompt)
        self.assertIn('não extrapole', prompt)

    def test_misaligned_column_names_are_not_presented_as_mapping(self):
        llm = MagicMock()
        llm.generate.return_value = 'Resumo.'
        with patch('services.interpretation_service.get_llm', return_value=llm):
            interpret_result('Pergunta', [('RJ', 10)], columns=['total'])
        self.assertIn('"colunas_na_ordem_dos_valores": null', llm.generate.call_args.args[0])

    def test_dataset_description_is_loaded_from_json(self):
        from services.interpretation_service import _get_dataset_context
        with patch('services.interpretation_service.load_metadata', return_value='{"descricao": "Descrição registrada"}'):
            self.assertIn('Descrição registrada', _get_dataset_context('leitos'))

    def test_empty_result_does_not_call_llm_and_reports_its_mode(self):
        with patch('services.interpretation_service.get_llm') as llm:
            text, mode = interpret_result('Pergunta', [], return_mode=True)
        llm.assert_not_called()
        self.assertEqual('deterministic_empty', mode)
        self.assertIn('Não encontrei registros', text)

    def test_identical_llm_text_is_not_misclassified_as_fallback(self):
        summary = 'São Paulo possui 10 registros.'
        llm = MagicMock()
        llm.generate.return_value = summary
        with patch('services.interpretation_service.get_llm', return_value=llm):
            self.assertEqual((summary, 'llm_grounded'), interpret_result('Pergunta', [(10,)], factual_summary=summary, return_mode=True))

    def test_timeout_and_blank_response_report_fallback(self):
        for value in ('', TimeoutError('timeout')):
            llm = MagicMock()
            if isinstance(value, Exception):
                llm.generate.side_effect = value
            else:
                llm.generate.return_value = value
            with patch('services.interpretation_service.get_llm', return_value=llm):
                self.assertEqual(('10 registros.', 'deterministic_fallback'), interpret_result('Pergunta', [(10,)], factual_summary='10 registros.', return_mode=True))

    def test_empty_llm_response_uses_factual_summary(self):
        llm = MagicMock()
        llm.generate.return_value = ""
        with patch("services.interpretation_service.get_llm", return_value=llm):
            response = interpret_result(
                "Apresente os resultados",
                [("SP", 10)],
                factual_summary="São Paulo possui 10 registros.",
            )
        self.assertEqual("São Paulo possui 10 registros.", response)

    def test_generic_fallback_does_not_expose_python_tuple(self):
        response = _fallback_interpretation(
            [("SP", 10, 20), ("RJ", 8, 15)],
            "Compare os resultados",
        )
        self.assertNotIn("('SP'", response)
        self.assertIn("Consulte a tabela", response)


if __name__ == "__main__":
    unittest.main()
