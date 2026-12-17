import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlglot import parse_one, exp
from services.analytical_contract import prepare_sql
from services.multibase_service import multibase_service
from services.sql_repair import repair_prompt

class IdentifierTests(unittest.TestCase):
    def test_alias_and_reference_survive_canonicalization(self):
        sql='WITH cidadãos AS (SELECT paciente_id AS identificação FROM vacinacao) SELECT COUNT(DISTINCT identificação) AS cidadãos_distintos FROM cidadãos ORDER BY cidadãos_distintos'
        fixed=multibase_service.canonicalize_sql_identifiers(prepare_sql(sql,''),['covid-19-vacinacao'])
        tree=parse_one(fixed,read='clickhouse')
        special=[n for n in tree.find_all(exp.Identifier) if not n.name.isascii()]
        self.assertTrue(special)
        self.assertTrue(all(n.args.get('quoted') for n in special))
        self.assertEqual(prepare_sql(fixed,''),fixed)

    def test_literals_filters_and_names_are_preserved(self):
        sql="SELECT paciente_id AS cidadãos_distintos, 'Reforço' AS descrição FROM vacinacao WHERE vacina_descricao_dose IN ('1ª Dose', 'Reforço')"
        before=parse_one(sql,read='clickhouse');after=parse_one(prepare_sql(sql,''),read='clickhouse')
        self.assertEqual([n.name for n in before.find_all(exp.Identifier)],[n.name for n in after.find_all(exp.Identifier)])
        self.assertEqual([n.this for n in before.find_all(exp.Literal)],[n.this for n in after.find_all(exp.Literal)])
        self.assertEqual(before.args['where'],after.args['where'])

    def test_quoted_spaces_and_ascii_remain_valid(self):
        sql='SELECT 1 AS "total de cidadãos", 2 AS total_doses'
        fixed=prepare_sql(sql,'')
        self.assertEqual(parse_one(sql,read='clickhouse'),parse_one(fixed,read='clickhouse'))

    def test_repair_targets_syntax_without_changing_filters(self):
        result=repair_prompt('Pergunta',[{'sql':'SELECT 1 AS cidadãos','errors':['SYNTAX_ERROR Unrecognized token']}])
        self.assertIn('crases',result)
        self.assertIn('não altere categorias',result)
