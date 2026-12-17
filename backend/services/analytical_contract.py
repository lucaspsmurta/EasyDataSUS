"""Conservative checks of explicit requests, not a semantic correctness oracle."""
import re
import unicodedata

from sqlglot import exp, parse_one


def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text.lower())
                   if not unicodedata.combining(c))


SQL_INSTRUCTIONS = """
Contrato analítico (prevalece sobre exemplos):
- Conte a entidade pedida: registros com COUNT(*), entidades distintas com COUNT(DISTINCT chave).
- Capacidade de leitos exige SUM, não COUNT de linhas nem MAX de uma linha.
- Preserve todos os filtros, indicadores, período e agrupamentos da pergunta.
- Aplique cada filtro à entidade mencionada. Código de município/CNES positivo
  significa código > 0; não acrescente filtro de teste laboratorial positivo.
- Ano/mês deve distinguir os anos; semana epidemiológica usa seu campo e ano.
- Para maior/menor, retorne somente os extremos, incluindo empates, usando uma CTE
  agregada e comparação com MAX/MIN da métrica. Não devolva o ranking inteiro.
- Não invente LIMIT. Use limite apenas quando solicitado; 'todos' inclui empates.
- Retorne somente as dimensões e métricas pedidas, sem contagens extras.
- Proteja denominadores com NULLIF(denominador, 0); resultado indefinido é NULL.
- Percentual/porcentagem deve estar na escala 0 a 100: 100.0 * numerador / denominador.
  Razão/proporção sem pedido de percentual permanece na escala de razão.
- Razão entre A e B significa A / B, nessa ordem. Não inverta numerador e denominador.
- Use parênteses para agrupar alternativas OR sob filtros comuns com AND.
- Indicadores simultâneos não são categorias exclusivas: não use CASE que perde sobreposições.
- Para 'ao menos um' indicador positivo, conte cada linha uma única vez:
  COUNTIF(indicador_a = 1 OR indicador_b = 1). Não some contagens individuais.
- Diferencie NULL de texto vazio. Respeite os rótulos literais e sua capitalização.
- Categoria literal exige igualdade exata. Use busca parcial (LIKE/position) apenas
  para a categoria cujo enunciado pede 'contém'; não estenda a busca às outras categorias.
- Dê às agregações aliases distintos dos campos físicos (ex.: total_febre, não febre),
  pois o ClickHouse pode substituir o alias no WHERE e rejeitar a consulta.
- Delimite identificadores com acentos ou espaços usando crases, inclusive suas referências.
- Não acrescente listas de categorias não solicitadas para restringir um pedido de todos os registros.
- IS NOT NULL não exclui ''. Para texto não vazio, use coluna != '' ou notEmpty(coluna).
- Nunca compare coluna numérica com ''. Se o pedido filtra sua representação textual,
  use toString(coluna) != ''; preserve separadamente filtros positivos como CNES > 0.
- Uma instrução para NÃO usar um campo não solicita esse campo. Nomes de saída podem
  ser aliases: municipio pode representar um código, não necessariamente a coluna MUNICIPIO.
- Coordenadas não zero exigem latitude != 0 E longitude != 0, além dos intervalos.
- positionCaseInsensitiveUTF8 recebe primeiro o texto/coluna e depois o trecho buscado.
- Percentuais por categoria sobre um total compartilhado exigem denominador global
  (subconsulta ou janela), não o total da própria categoria agrupada.
- Preserve formatos explicitados: AAAA-MM usa formatDateTime(data, '%Y-%m'),
  não um inteiro AAAAMM. Nomes de indicadores retornados como texto devem manter a grafia pedida.
- Idade exige magnitude e unidade; não suponha que todo valor esteja em anos.
- Aceite SELECT ou WITH. Se não puder atender à intenção, não substitua por outra consulta.
"""


def quote_special_identifiers(tree):
    for identifier in tree.find_all(exp.Identifier):
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', identifier.name):
            identifier.set('quoted', True)
    return tree


def group_period_alternatives(tree):
    for where in tree.find_all(exp.Where):
        predicate = where.this
        if not isinstance(predicate, exp.Or) or not isinstance(predicate.left, exp.And):
            continue
        period, first = predicate.left.left, predicate.left.right
        if not (isinstance(period, exp.EQ) and isinstance(period.left, exp.Column)
                and period.left.name.lower() == 'comp' and isinstance(period.right, exp.Subquery)):
            continue
        alternatives = (first, predicate.right)
        if not all(isinstance(item, (exp.Like, exp.EQ)) and isinstance(item.right, exp.Literal)
                   for item in alternatives):
            continue
        if first.left != predicate.right.left or not first.left.find(exp.Column):
            continue
        where.set('this', exp.and_(period.copy(), exp.or_(first.copy(), predicate.right.copy())))


def prepare_sql(sql, question):
    """Quote special identifiers and protect division; never guess filters or grouping."""
    tree = quote_special_identifiers(parse_one(sql, read='clickhouse'))
    q = normalize(question)
    if 'remover espacos nas extremidades' in q and 'comeca com' in q:
        for match in tree.find_all(exp.Like):
            field, pattern = match.this, match.expression
            if not (isinstance(field, exp.Column) and isinstance(pattern, exp.Literal) and pattern.is_string):
                continue
            if not re.search(r'\b' + re.escape(field.name.lower()) + r'\b,?\s+apos remover espacos nas extremidades,?\s+comeca com', q):
                continue
            prefix = pattern.this.lstrip(' ').removesuffix('%')
            if pattern.this.endswith('%') and prefix.isalnum() and f"'{prefix}'" in question:
                match.set('this', exp.Anonymous(this='trimBoth', expressions=[field.copy()]))
                match.set('expression', exp.Literal.string(prefix + '%'))
    if 'sem distinguir maiusculas' in q:
        likes = list(tree.find_all(exp.Like))
        if len(likes) == 1 and type(likes[0]) is exp.Like:
            likes[0].replace(exp.ILike(**likes[0].args))
    if re.search(r'maior (?:competencia|comp)\b|competencia mais recente', q):
        group_period_alternatives(tree)
    if 'nulo' in q or 'null' in q or re.search(r'percentual|porcentagem|percentagem|\brazao\b|para cada registro|registros.*por ubs', q):
        for division in tree.find_all(exp.Div):
            denominator = division.expression
            if not isinstance(denominator, exp.Nullif):
                division.set('expression', exp.Nullif(this=denominator.copy(), expression=exp.Literal.number(0)))
    return tree.sql(dialect='clickhouse')


def explicitly_mentions_column(question, column):
    name = re.escape(column)
    mentions = list(re.finditer(r'\b' + name + r'\b', question, re.IGNORECASE))
    if not mentions:
        return False
    # Generic nouns need evidence of an identifier, not just prose.
    if column.lower() not in {'nome', 'descricao', 'codigo', 'tipo', 'valor', 'municipio', 'uti'}:
        return True
    for match in mentions:
        before, after = question[:match.start()], question[match.end():]
        if column.lower() != 'uti' and match.group().isupper() and not question.isupper():
            return True
        if before.endswith('`') and after.startswith('`'):
            return True
        if re.search(r'\b(?:campo|coluna)\s+[\'"]?$', before, re.IGNORECASE):
            return True
        if re.match(r'\s*(?:!=|<>|>=|<=|=|>|<)', after):
            return True
    return False


def contract_errors(sql, question, columns=()):
    """Detect a few explicit violations; passing does not establish correctness."""
    try:
        tree = parse_one(sql, read='clickhouse')
    except Exception:
        return ['SQL não pôde ser analisado']
    q = normalize(question)
    errors = []
    for select in tree.find_all(exp.Select):
        if select.args.get('group') or not any(isinstance(item.unalias(), exp.AggFunc)
                                                for item in select.expressions):
            continue
        if any(isinstance(item.unalias(), exp.Case) and item.find(exp.Column)
               and not item.find(exp.AggFunc, exp.Window, exp.Subquery) for item in select.expressions):
            errors.append('CASE por linha junto de agregação sem GROUP BY. Classifique as linhas sem COUNT em uma CTE e agrupe o resultado na próxima etapa.')
    # Technical field names explicitly requested must not disappear.
    used = {c.name.lower() for c in tree.find_all(exp.Column)}
    if 'nome do indicador' in q and tree.find(exp.Union):
        for branch in tree.find_all(exp.Select):
            if not isinstance(branch.parent, exp.Union):
                continue
            labels = [item.unalias().this for item in branch.expressions
                      if isinstance(item.unalias(), exp.Literal) and item.unalias().is_string]
            fields = {column.name for column in branch.find_all(exp.Column)
                      if explicitly_mentions_column(question, column.name)}
            if len(fields) == len(labels) == 1 and labels[0] not in fields:
                errors.append(f"Retorne o identificador literal '{next(iter(fields))}' como nome do indicador neste ramo.")
    if re.search(r'para cada registro|registros.*por ubs|\brazao\b', q) and not next(tree.find_all(exp.Div), None):
        errors.append('Foi pedida uma razão: calcule numerador / NULLIF(denominador, 0), não apenas contagens separadas')
    if 'faixa' in q and ('etaria' in q or 'idade' in q):
        if isinstance(tree, exp.Union) and not any(
                isinstance(projection.unalias(), exp.Literal) and projection.unalias().is_string
                for select in tree.find_all(exp.Select) for projection in select.expressions):
            errors.append('Cada grupo da UNION deve identificar a faixa etária na saída; não devolva contagens sem o rótulo da faixa')
    if (re.match(r'qual (?:e )?o percentual de linhas\b', q)
            and not re.search(r'\bpor\b|retorne (?:tambem|a contagem)|e (?:o total|a contagem)', q)
            and len(tree.expressions) != 1):
        errors.append('A pergunta pede somente um percentual: projete apenas essa métrica, sem contagens auxiliares')
    scale_question = re.sub(r'nao (?:em )?(?:percentual|porcentagem|percentagem)', '', q)
    if re.search(r'\bmultipli(?:que|car) (?:a )?razao por 100\b', q):
        scale_question += ' percentual'
    if re.search(r'percentual|porcentagem|percentagem|%', scale_question) and next(tree.find_all(exp.Div), None):
        scalars = {literal.this for literal in tree.find_all(exp.Literal) if not literal.is_string}
        if not scalars.intersection({'100', '100.0', '0.01'}):
            errors.append('Percentual exige escala 0 a 100, não apenas a razão; multiplique o numerador por 100.0')
    ratio_only = (bool(re.search(r'\brazao\b|para cada registro|registros.*por ubs', q))
                  and not re.search(r'percentual|porcentagem|percentagem|%', scale_question))
    if ratio_only or (re.search(r'nao (?:em )?percentual', q) and re.search(r'\brazao\b', q)):
        for multiplication in tree.find_all(exp.Mul):
            if any(isinstance(value, exp.Literal) and value.this in {'100','100.0'}
                   for value in (multiplication.this, multiplication.expression)):
                errors.append('Foi pedida razão, não percentual: não multiplique por 100')
                break
    if 'sem distinguir maiusculas' in q:
        for like in tree.find_all(exp.Like):
            if not isinstance(like, exp.ILike) and 'lower' not in like.sql().lower():
                errors.append('LIKE distingue maiúsculas: use busca sem distinção de caixa')
    for function in tree.find_all(exp.Anonymous):
        if function.name.lower() == 'positioncaseinsensitiveutf8':
            args = function.expressions
            if len(args) == 2 and isinstance(args[0], exp.Literal) and list(args[1].find_all(exp.Column)):
                errors.append('positionCaseInsensitiveUTF8: coluna/texto primeiro, trecho buscado depois')
    if re.search(r'ao menos um|pelo menos um|qualquer um', q):
        conditional_counts = [agg for agg in tree.find_all(exp.AggFunc)
            if isinstance(agg, (exp.Sum, exp.CountIf)) and list(agg.find_all(exp.Column))]
        if len(conditional_counts) > 1 and next(tree.find_all(exp.Add), None):
            errors.append('Não some contagens de indicadores sobrepostos; conte linhas com OR entre os indicadores, uma vez por linha')
    for column in columns:
        if re.search(r'(?:nao (?:use|utilize)|nao substitua por|nao (?:troque|substitua)\s+[^.;,]+?\s+por)\s+'
                     + re.escape(column.lower()) + r'\b', q):
            if column.lower() in used:
                errors.append('Campo explicitamente excluído: ' + column)
            continue
        if explicitly_mentions_column(question, column) and column.lower() not in used:
            errors.append('Campo solicitado ausente: ' + column)
    if re.search(r'sem limit|todos os|todas as|inclua todos', q) and tree.args.get('limit'):
        errors.append('LIMIT externo contradiz pedido de resultado completo/empates')
    if ('ano/mes' in q or 'ano e mes' in q) and 'year' not in sql.lower() and not re.search(r'%[Yy]|YYYY|toStartOfMonth', sql):
        errors.append('Agrupamento mensal deve preservar o ano')
    where = tree.args.get('where')
    filtered_extreme = bool(where and any(
        isinstance(node, exp.In) and node.args.get('query')
        and next(node.args['query'].find_all(exp.Max, exp.Min), None)
        and not next(node.args['query'].find_all(exp.Limit), None)
        for node in where.walk()))
    if ('empatad' in q and tree.args.get('group') and not tree.args.get('having')
            and not tree.args.get('qualify') and not filtered_extreme):
        errors.append('Agregação simples não seleciona somente extremos empatados; use CTE e MAX/MIN')
    # Detect the common failed repair: remove LIMIT but leave the entire ranking.
    # Restrict to ordered outer queries without selection, windows or extrema of a metric.
    metric_extrema = [node for node in tree.find_all(exp.Max, exp.Min)
                      if not (isinstance(node.this, exp.Column) and node.this.name.lower() == 'comp')]
    if (re.search(r'empatad|empates', q) and re.search(r'\bmaior|\bmenor|\bmais registros|\bmais leitos|\bmais notificacoes', q) and tree.args.get('order')
            and not any(tree.args.get(k) for k in ('having', 'qualify', 'limit'))
            and not (where and where.find(exp.Subquery))
            and not metric_extrema and not next(tree.find_all(exp.Window), None)):
        errors.append('ORDER BY apenas ordena o ranking; filtre a métrica pelo MAX/MIN global para retornar somente os extremos empatados')
    if isinstance(columns, dict):
        numeric = set()
        textual = set()
        for column, info in columns.items():
            kind = str(info.get('type', info.get('tipo', ''))) if isinstance(info, dict) else str(info)
            if re.search(r'\b(?:U?Int\d*|Float\d*|Decimal\w*|BIGINT|INTEGER|SMALLINT|DOUBLE|NUMBER)\b', kind, re.I):
                numeric.add(column.lower())
            if re.search(r'\b(?:String|FixedString|VARCHAR|CHAR|TEXT)\b', kind, re.I):
                textual.add(column.lower())
        for comparison in tree.find_all(exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE):
            for field,literal in ((comparison.this,comparison.expression),(comparison.expression,comparison.this)):
                if (isinstance(field,exp.Column) and field.name.lower() in textual
                        and isinstance(literal,exp.Literal) and not literal.is_string):
                    errors.append(f'{field.name} é textual: não compare diretamente com número. Use valores textuais documentados; não converta siglas de UF para números.')
        for comparison in tree.find_all(exp.EQ, exp.NEQ):
            for field, literal in ((comparison.this, comparison.expression), (comparison.expression, comparison.this)):
                if (isinstance(field, exp.Column) and field.name.lower() in numeric
                        and isinstance(literal, exp.Literal) and literal.is_string and literal.this == ''):
                    errors.append(f'{field.name} é numérico: não compare com string vazia; para representação textual use toString({field.sql()}) e preserve os demais filtros')
    if re.search(r'maior (?:competencia|comp)\b|competencia mais recente|levantamento mais recente', q):
        def constrains_period(node):
            if isinstance(node, exp.Paren):
                return constrains_period(node.this)
            if isinstance(node, exp.And):
                return constrains_period(node.this) or constrains_period(node.expression)
            if isinstance(node, exp.Or):
                return constrains_period(node.this) and constrains_period(node.expression)
            return any(c.name.lower() == 'comp' for c in node.find_all(exp.Column))
        # Check physical bed scans, including scans inside CTEs, but not MAX(COMP) subqueries.
        for select in tree.find_all(exp.Select):
            source = select.args.get('from_') or select.args.get('from')
            if not source or not isinstance(source.this, exp.Table) or source.this.name.lower() != 'leitos':
                continue
            if len(select.expressions) == 1 and isinstance(select.expressions[0].unalias(), exp.Max):
                continue
            where = select.args.get('where')
            # A scalar MAX(COMP) joined by equality also constrains the snapshot.
            joined_period = False
            from sqlglot.optimizer.scope import Scope, traverse_scope
            scope = next((s for s in traverse_scope(tree) if s.expression is select), None)
            for join in select.args.get('joins', []):
                if join.args.get('side') or str(join.args.get('kind') or '').upper() not in ('', 'INNER'):
                    continue
                on = join.args.get('on')
                if not isinstance(on, exp.EQ) or not isinstance(join.this, exp.Table) or scope is None:
                    continue
                right = scope.sources.get(join.this.alias_or_name)
                if not isinstance(right, Scope) or not isinstance(right.expression, exp.Select):
                    continue
                scalar = right.expression
                if scalar.args.get('group') or len(scalar.expressions) != 1:
                    continue
                projection = scalar.expressions[0]
                metric = projection.unalias()
                if not isinstance(metric, exp.Max) or not isinstance(metric.this, exp.Column) or metric.this.name.lower() != 'comp':
                    continue
                scalar_from = scalar.args.get('from_') or scalar.args.get('from')
                if not scalar_from or not isinstance(scalar_from.this, exp.Table) or scalar_from.this.name.lower() != 'leitos':
                    continue
                for left, right_column in ((on.this,on.expression),(on.expression,on.this)):
                    if (isinstance(left,exp.Column) and left.name.lower()=='comp'
                            and left.table in ('',source.this.alias_or_name)
                            and isinstance(right_column,exp.Column)
                            and right_column.table==join.this.alias_or_name
                            and right_column.name==projection.alias_or_name):
                        joined_period = True
            if not joined_period and (not where or not constrains_period(where.this)):
                errors.append('Filtro de competência ausente em uma alternativa OR; agrupe as alternativas sob o filtro temporal')
    return errors
