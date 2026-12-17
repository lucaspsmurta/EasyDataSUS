import sys, unittest
from pathlib import Path
from unittest.mock import patch
import json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from services.domain_requirements import person_count_limitation,domain_errors


class ResidenceTests(unittest.TestCase):
    def test_eligible_groups(self):
        question = 'Para cada UF de residência com sigla não nula e diferente da string vazia, inclua todas as UFs com zero.'
        def errors(predicate):
            sql = "SELECT paciente_endereco_uf, countIf(vacina_descricao_dose = '1ª Dose') FROM vacinacao WHERE " + predicate + " GROUP BY paciente_endereco_uf"
            return domain_errors(sql, question, ['covid-19-vacinacao'])
        self.assertTrue(errors('paciente_endereco_uf IS NOT NULL'))
        self.assertTrue(errors("paciente_endereco_uf != '' OR 1=1"))
        self.assertTrue(errors("paciente_endereco_uf != '' AND vacina_descricao_dose = '1ª Dose'"))
        self.assertEqual(errors("paciente_endereco_uf IS NOT NULL AND paciente_endereco_uf <> ''"), [])
        self.assertEqual(errors("notEmpty(paciente_endereco_uf)"), [])
from routes.query import _detect_unanswerable_request
class PersonTests(unittest.TestCase):
    def test_age_count_is_blocked(self):
        q='Quantos cidadãos distintos receberam pelo menos uma dose da vacina?'
        self.assertIsNone(_detect_unanswerable_request(q,['covid-19-vacinacao']))
        self.assertTrue(domain_errors('SELECT COUNT(DISTINCT paciente_idade) FROM vacinacao',q,['covid-19-vacinacao']))
    def test_dose_and_age_questions_unaffected(self):
        for q in ['Quantas doses foram aplicadas?', 'Quantas idades distintas há?', 'Conte registros, não pessoas distintas.']:
            self.assertIsNone(person_count_limitation(q,['covid-19-vacinacao']))
    def test_other_domains_unaffected(self):
        self.assertIsNone(person_count_limitation('Quantos pacientes distintos tiveram SRAG?', ['surtos-srag','covid-19-vacinacao']))

    def test_documented_key_is_accepted(self):
        q='Quantas pessoas distintas foram vacinadas em todo o período?'
        sql="SELECT COUNT(DISTINCT nullIf(trimBoth(paciente_id), '')) FROM vacinacao"
        self.assertEqual(domain_errors(sql,q,['covid-19-vacinacao']),[])

    def test_unsolicited_dose_filter_is_rejected(self):
        sql="SELECT COUNT(DISTINCT paciente_id) FROM vacinacao WHERE vacina_descricao_dose IN ('1ª Dose', '2ª Dose', 'Reforço')"
        self.assertTrue(domain_errors(sql,'Quantas pessoas distintas receberam pelo menos uma dose?', ['covid-19-vacinacao']))
        self.assertEqual(domain_errors(sql,'Quantas pessoas distintas receberam primeira dose, segunda dose ou reforço?', ['covid-19-vacinacao']),[])

    def test_count_rows_not_accepted_as_people(self):
        self.assertTrue(domain_errors('SELECT COUNT(*) FROM vacinacao','Quantas pessoas distintas foram vacinadas?', ['covid-19-vacinacao']))

    def test_missing_documented_key_remains_a_limitation(self):
        with patch('services.domain_requirements.load_metadata',return_value=json.dumps({'colunas_principais': {'paciente_idade': {}}})):
            self.assertIsNotNone(person_count_limitation('Quantas pessoas distintas foram vacinadas?', ['covid-19-vacinacao']))
