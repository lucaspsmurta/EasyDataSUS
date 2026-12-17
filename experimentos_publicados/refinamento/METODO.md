# Cobertura e complexidade das consultas

## Unidade de avaliação e cobertura

A unidade primária é o par pergunta–referência, identificado pelo ID, com 15 casos por domínio individual e oito de integração. Não se trata de amostra probabilística de gestores, demandas ou consultas. A análise foi feita depois do desenvolvimento. Os critérios de classificação leem apenas o catálogo e o SQL de referência, antes de acessar o desempenho. Os enunciados e os SQLs constam em ../referencias/referencias_68_estruturadas_v2.json. Um caso pode exercitar várias capacidades: percentuais de cobertura não são somáveis.

A matriz de 68 × 25 é uma operacionalização local. A presença de uma operação indica que foi exercitada pelo SQL escolhido, não que seja a única solução, nem que uma falha seja causada por ela. Distinguem-se:

- **Agregações:** COUNT, countIf, distinção (DISTINCT ou uniqExact) e SUM. Um countIf pode filtrar sem WHERE.
- **Recortes e cálculos:** WHERE, GROUP BY, múltiplas chaves no mesmo agrupamento, divisão, subtração, escala percentual (multiplicação por 100 e divisão), razão diretamente projetada sem multiplicação e classificação por multiIf. A divisão também serve à conversão de idades e ao cálculo de medianas.
- **Tempo e seleção:** MAX(COMP) para competência; outros MIN/MAX para extremos de medida; formatação mensal ou ano com semana para as séries do catálogo; ORDER BY para ordenação explícita.
- **Composição:** múltiplos SELECT, CTE, UNION, mais de uma fonte prevista, três fontes, JOIN, HAVING, LIMIT e janela. A existência de JOIN foi conferida contra a indicação de integração nos 68 casos. LIMIT e janelas não apareceram nas referências, o que não indica incapacidade do sistema.

## Complexidade estrutural

Referencial: [Yu et al., Spider (2018)](https://aclanthology.org/D18-1425/) e [avaliador dos autores, funções count_component1, count_component2, count_others e eval_hardness](https://github.com/taoyds/spider/blob/master/evaluation.py#L281). Aplicaram-se as condições de decisão do avaliador, em ordem, a **contagens adaptadas** para a árvore SQLGlot do ClickHouse. Não se trata de execução oficial do Spider nem de comparação de desempenho com o benchmark.

1. B: ocorrências de WHERE, GROUP BY, ORDER BY, LIMIT, JOIN e de OR/LIKE/ILIKE em predicados de WHERE, HAVING ou JOIN. Não se contam OR internos a countIf em uma projeção.
2. N: quantidade de SELECT menos um, incluindo blocos de CTE, subconsultas e ramos adicionais de UNION. Mede composição, não profundidade máxima.
3. O: um ponto por condição presente: mais de uma agregação na árvore; algum SELECT com várias projeções; algum WHERE composto com AND/OR; algum GROUP BY com várias chaves. Varia de 0 a 4.

| Prioridade | Classe | Condição (aplica-se a primeira satisfeita) |
|---|---|---|
| 1 | Fácil | N=0, B≤1, O=0 |
| 2 | Média | N=0 e [(B≤1 e O≤2) ou (B≤2 e O<2)] |
| 3 | Difícil | N=0 e [(B≤2 e O>2) ou (B=3 e O≤2)]; ou N=1, B≤1 e O=0 |
| 4 | Extra | Demais combinações |

As adaptações contam componentes de todos os blocos e agregações específicas do dialeto, inclusive countIf e uniqExact. A forma de escrever o SQL influencia a classe. Há uma descontinuidade nos limiares originais: (B,N,O)=(2,0,2) cai em Extra, mas (2,0,3) cai em Difícil. Não interpretar os rótulos como uma escala contínua ou como medida de esforço humano. Por exemplo, Q17 é Extra e Q25 é Difícil. Não se recalibraram os cortes em função dos resultados.
