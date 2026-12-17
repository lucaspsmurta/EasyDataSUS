import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.domain_requirements import domain_errors
from services.analytical_contract import contract_errors
from services.multibase_service import multibase_service


class RemainingFailuresTests(unittest.TestCase):
    def test_residence_code_is_authorized(self):
        sql = "SELECT paciente_endereco_coIbgeMunicipio AS municipio, count() AS total FROM vacinacao GROUP BY municipio"
        result = multibase_service.validate_sql(sql, ['covid-19-vacinacao'], [])
        self.assertTrue(result.valid, result.errors)

    def test_explicit_sum_requires_aggregation(self):
        question = 'Quais as somas de UTI_ADULTO_EXIST e UTI_NEONATAL_EXIST?'
        self.assertTrue(domain_errors('SELECT UTI_ADULTO_EXIST, UTI_NEONATAL_EXIST FROM leitos', question, ['leitos']))
        self.assertFalse(domain_errors('SELECT sum(UTI_ADULTO_EXIST), sum(UTI_NEONATAL_EXIST) FROM leitos', question, ['leitos']))

    def test_empates_is_not_just_ranking(self):
        sql = 'WITH s AS (SELECT sg_uf_not, count() AS n FROM srag GROUP BY sg_uf_not) SELECT * FROM s ORDER BY n DESC'
        self.assertTrue(contract_errors(sql, 'Selecione a maior contagem incluindo todos os empates', []))

    def test_age_group_and_zero(self):
        q = 'Qual faixa tem mais registros? Exclua idades negativas.'
        bad = 'SELECT nu_idade_n AS age, count() FROM srag WHERE nu_idade_n > 0 GROUP BY age'
        self.assertEqual(len(domain_errors(bad, q, ['surtos-srag'])), 2)
        good = "SELECT CASE WHEN nu_idade_n < 18 THEN 'jovem' ELSE 'adulto' END AS faixa, count() FROM srag WHERE nu_idade_n >= 0 GROUP BY faixa"
        self.assertFalse(domain_errors(good, q, ['surtos-srag']))
