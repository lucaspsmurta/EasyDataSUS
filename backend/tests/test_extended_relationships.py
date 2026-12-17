import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.relationship_service import relationship_service as registry
from services.multibase_service import multibase_service as service


class ExtendedRelationshipTests(unittest.TestCase):
    def test_four_former_limitations_have_connected_relationships(self):
        cases = [
            (['surtos-srag', 'leitos'], 'Estado com mais notificações e leitos UTI SUS'),
            (['surtos-srag', 'leitos'], 'Estado com mais hospitalizações e leitos'),
            (['covid-19-vacinacao', 'atencao-basica'], 'Registros de vacinação por UBS em cada estado'),
            (['surtos-srag', 'atencao-basica', 'leitos'], 'Municípios acima da mediana de SRAG e abaixo da mediana de leitos'),
        ]
        for datasets, question in cases:
            with self.subTest(question=question):
                relations = registry.find_relationships(datasets, question)
                self.assertTrue(service.relationships_cover(datasets, relations))
                self.assertEqual(len({r.common_dimension for r in relations}), 1)

    def test_municipal_graph_does_not_mix_state_counts(self):
        relations = registry.find_relationships(['surtos-srag', 'atencao-basica', 'leitos'], 'Por município')
        self.assertEqual({r.id for r in relations}, {'srag_ubs_municipio_notificacao', 'ubs_leitos_municipio'})

    def test_state_beds_queries_allow_preaggregated_left_join(self):
        datasets = ['surtos-srag', 'leitos']
        relations = registry.find_relationships(datasets, 'Por estado')
        for measure, where in [('UTI_TOTAL_SUS', ''), ('LEITOS_EXISTENTES', 'WHERE hospital = 1')]:
            sql = f'''WITH s AS (SELECT sg_uf_not AS uf_s, count() AS n FROM srag {where} GROUP BY sg_uf_not),
            l AS (SELECT UF AS uf_l, sum({measure}) AS beds, max(COMP) AS period, 1 AS present
            FROM leitos WHERE COMP = (SELECT max(COMP) FROM leitos) GROUP BY UF)
            SELECT s.uf_s, s.n, if(l.present=1,l.beds,NULL) AS beds_known, l.period
            FROM s LEFT JOIN l ON s.uf_s=l.uf_l WHERE s.n=(SELECT max(n) FROM s)'''
            result = service.validate_sql(sql, datasets, relations)
            self.assertTrue(result.valid, result.errors)

    def test_vaccination_ubs_requires_numeric_state_conversion(self):
        datasets = ['covid-19-vacinacao', 'atencao-basica']
        relations = registry.find_relationships(datasets, 'Por estado')
        r = relations[0]
        sql = f'''WITH v AS (SELECT {r.source_key_expression} AS state_v, count() AS doses
        FROM vacinacao GROUP BY state_v), u AS (SELECT {r.target_key_expression} AS state_u,
        uniqExact(cnes) AS units FROM atencao_basica GROUP BY state_u)
        SELECT v.state_v, v.doses, u.units, v.doses/nullIf(u.units,0) AS ratio
        FROM v INNER JOIN u ON v.state_v=u.state_u'''
        result = service.validate_sql(sql, datasets, relations)
        self.assertTrue(result.valid, result.errors)
        bad = sql.replace(r.target_key_expression, 'uf')
        self.assertFalse(service.validate_sql(bad, datasets, relations).valid)

    def test_three_bases_medians_use_common_population(self):
        datasets = ['surtos-srag', 'atencao-basica', 'leitos']
        relations = registry.find_relationships(datasets, 'Por município')
        sql = '''WITH s AS (SELECT co_mun_not AS code_s, count() AS notifications FROM srag GROUP BY co_mun_not),
        u AS (SELECT toUInt32OrNull(toString(ibge)) AS code_u, uniqExact(cnes) AS units FROM atencao_basica GROUP BY code_u),
        l AS (SELECT toUInt32OrNull(CO_IBGE) AS code_l, sum(LEITOS_EXISTENTES) AS beds, max(COMP) AS period
        FROM leitos WHERE COMP=(SELECT max(COMP) FROM leitos) GROUP BY code_l HAVING count(LEITOS_EXISTENTES)>0),
        common AS (SELECT s.code_s, s.notifications, u.units, l.beds, l.period FROM s
        INNER JOIN u ON s.code_s=u.code_u INNER JOIN l ON u.code_u=l.code_l WHERE u.units>0)
        SELECT * FROM common WHERE notifications>(SELECT medianExact(notifications) FROM common)
        AND beds<(SELECT medianExact(beds) FROM common)'''
        result = service.validate_sql(sql, datasets, relations)
        self.assertTrue(result.valid, result.errors)

    def test_unregistered_dimension_remains_unsupported(self):
        datasets = ['surtos-srag', 'leitos']
        self.assertFalse(service.relationships_cover(datasets, registry.find_relationships(datasets, 'Por município')))


if __name__ == '__main__':
    unittest.main()
