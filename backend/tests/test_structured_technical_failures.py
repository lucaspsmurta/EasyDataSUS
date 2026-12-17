import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.analytical_contract import contract_errors, prepare_sql
from services.conversational_sql import violations
from services.domain_requirements import domain_errors
from services.multibase_service import multibase_service as service, rename_shadowing_ctes
from services.relationship_service import relationship_service
from services.sql_repair import repair_prompt
from services.sql_service import extract_sql


class StructuredTechnicalFailuresTests(unittest.TestCase):
    def test_dose_total_respects_explicit_scope(self):
        sql = "SELECT count(*) FROM vacinacao WHERE vacina_descricao_dose='1ª Dose'"
        self.assertTrue(violations(sql, 'Total de doses aplicadas', ['covid-19-vacinacao']))
        self.assertFalse(violations(sql, 'Total de doses de reforço e primeira dose', ['covid-19-vacinacao']))
        self.assertFalse(violations("SELECT count(*) FROM vacinacao", 'Total de doses', ['covid-19-vacinacao']))

    def test_all_period_does_not_authorize_invented_dates(self):
        sql = "SELECT count(*) FROM dados WHERE data >= '2022-01-01'"
        self.assertTrue(violations(sql, 'Todo o período disponível', []))
        self.assertFalse(violations(sql, 'Todo o período desde 2022', []))

    def test_separate_symptoms_are_not_a_joint_distribution(self):
        sql = 'SELECT febre, tosse, count(*) FROM srag GROUP BY febre, tosse'
        self.assertTrue(violations(sql, 'Conte sintomas separadamente', ['surtos-srag']))
        self.assertFalse(violations(sql, 'Conte as combinações de sintomas', ['surtos-srag']))

    def test_order_uses_physical_case_and_preserves_output_alias(self):
        sql = 'SELECT ibge AS Municipio, bairro FROM atencao_basica ORDER BY MUNICIPIO, BAIRRO'
        fixed = service.canonicalize_sql_identifiers(sql, ['atencao-basica'])
        self.assertIn('ORDER BY Municipio, bairro', fixed)

    def test_period_constraint_covers_both_prefixes_only_with_common_period(self):
        sql = "SELECT codigo FROM dados WHERE COMP=(SELECT max(COMP) FROM dados) AND codigo LIKE 'A%' OR codigo LIKE 'B%'"
        fixed = prepare_sql(sql, 'Considere somente a competência mais recente.')
        self.assertIn("AND (codigo LIKE 'A%' OR codigo LIKE 'B%')", fixed)
        self.assertNotIn('AND (codigo', prepare_sql(sql, 'Considere períodos diferentes.'))
        unrelated = sql.replace("OR codigo", "OR outro")
        self.assertNotIn('AND (codigo', prepare_sql(unrelated, 'Competência mais recente'))

    def test_row_classification_and_count_require_grouping(self):
        sql = "SELECT CASE WHEN valor < 10 THEN 'A' ELSE 'B' END AS classe, count(*) FROM dados"
        self.assertTrue(contract_errors(sql, 'Conte por classe'))
        self.assertFalse(contract_errors(sql + ' GROUP BY classe', 'Conte por classe'))

    def test_eligibility_does_not_select_extreme(self):
        request = 'Maior valor, incluindo todos os empatados.'
        sql = 'SELECT categoria, valor FROM totais WHERE base > 0'
        self.assertTrue(contract_errors(sql + ' ORDER BY valor DESC', request))
        self.assertFalse(contract_errors(sql + ' AND valor = (SELECT max(valor) FROM totais WHERE base > 0) ORDER BY valor DESC', request))

    def test_repeated_error_changes_repair_strategy(self):
        attempt = {'sql': 'SELECT erro_antigo', 'errors': ['JOIN não autorizado']}
        self.assertNotIn('erro_antigo', repair_prompt('pedido', [attempt, attempt]))
        self.assertIn('erro_antigo', repair_prompt('pedido', [attempt]))

    def test_trim_requested_prefix_only(self):
        sql = "SELECT codigo FROM cadastro WHERE codigo LIKE ' 4%' AND nome LIKE ' 4%'"
        fixed = prepare_sql(sql, "codigo, após remover espaços nas extremidades, começa com '4'")
        self.assertIn("trimBoth(codigo) LIKE '4%'", fixed)
        self.assertIn("nome LIKE ' 4%'", fixed)

    def test_indicator_identifier_not_translated_label(self):
        sql = "SELECT 'Texto' AS indicador, countIf(flag_a=1) FROM dados UNION ALL SELECT 'flag_b',countIf(flag_b=1) FROM dados"
        question = 'Entre flag_a e flag_b, retorne o nome do indicador.'
        self.assertTrue(contract_errors(sql, question))
        self.assertFalse(contract_errors(sql.replace('Texto', 'flag_a'), question))

    def test_cte_rename_preserves_physical_sources(self):
        sql = ('WITH leitos AS (SELECT UF FROM leitos WHERE COMP = (SELECT MAX(COMP) FROM leitos)) '
               'SELECT dados.UF FROM leitos AS dados')
        fixed = rename_shadowing_ctes(sql, {'leitos'})
        self.assertEqual(fixed.count('FROM leitos'), 2)
        self.assertIn('FROM agg_leitos AS dados', fixed)

    def test_uti_acronym_is_not_an_explicit_srag_indicator(self):
        sql = 'SELECT sum(UTI_TOTAL_SUS) AS uti_sus FROM leitos'
        question = 'Consulte leitos de UTI SUS. Retorne a soma de UTI_TOTAL_SUS. Saída: uti_sus.'
        self.assertEqual(contract_errors(sql, question, ['uti', 'UTI_TOTAL_SUS']), [])
        self.assertEqual(domain_errors(sql, question, ['leitos', 'surtos-srag']), [])
        self.assertIn('Campo solicitado ausente: uti', contract_errors(sql, 'Filtre uti = 1', ['uti']))
        self.assertIn('Campo solicitado ausente: uti', contract_errors(sql, 'Use o campo UTI', ['uti']))

    def test_sum_still_requires_requested_physical_measure(self):
        question = 'Retorne a soma de UTI_TOTAL_SUS, com saída uti_sus.'
        self.assertTrue(domain_errors('SELECT UTI_TOTAL_SUS AS uti_sus FROM leitos', question, ['leitos']))
        self.assertTrue(domain_errors('SELECT sum(UTI_TOTAL_EXIST) AS uti_sus FROM leitos', question, ['leitos']))

    def test_cte_collision_has_actionable_error(self):
        datasets = ['leitos', 'surtos-srag']
        relations = relationship_service.find_relationships(datasets, 'Por estado')
        sql = 'WITH leitos AS (SELECT UF FROM leitos) SELECT * FROM leitos'
        result = service.validate_sql(sql, datasets, relations)
        self.assertFalse(result.valid)
        self.assertIn('CTE oculta tabela física', result.errors[0])

    def test_unused_cte_does_not_shadow_physical_column_case(self):
        sql = '''WITH s AS (SELECT sg_uf_not AS uf FROM srag),
        l AS (SELECT uf, sum(UTI_TOTAL_SUS) AS beds FROM leitos GROUP BY uf)
        SELECT s.uf, l.beds FROM s JOIN l ON s.uf=l.uf'''
        canonical = service.canonicalize_sql_identifiers(sql, ['leitos', 'surtos-srag'])
        self.assertIn('SELECT UF, sum(UTI_TOTAL_SUS)', canonical)
        self.assertIn('s.uf = l.UF', canonical)

    def test_parser_errors_are_available_without_accepting_bad_sql(self):
        sql = 'SELECT FROM ('
        self.assertIsNone(extract_sql(sql))
        with self.assertRaises(Exception):
            extract_sql(sql, raise_parse_error=True)
        self.assertIsNone(extract_sql('SELECT 1; DROP TABLE leitos', raise_parse_error=True))

    def test_repair_explains_alias_scope(self):
        prompt = repair_prompt('Pergunta', [{'sql': 'SELECT 1', 'errors': ['Resolve identifier from parent scope: UNSUPPORTED_METHOD']}])
        self.assertIn('Calcule a métrica em uma CTE', prompt)

    def test_repair_preserves_median_definition(self):
        prompt = repair_prompt('Pergunta', [{'sql': None, 'errors': ['ParseError quantileExactInclusive']}])
        self.assertIn('média dos dois centrais', prompt)
        self.assertIn('universo comum', prompt)


if __name__ == '__main__':
    unittest.main()
