"""Check explicit domain measures without consulting evaluation references."""
import re
import json
from metadata.loader import load_metadata
from sqlglot import exp, parse_one
from services.analytical_contract import normalize


def asks_distinct_people(question, datasets):
    q = normalize(question)
    q = re.sub(r'\bnao\s+(?:conte\s+)?(?:pessoas|pacientes|cidadaos)\s+distint\w*', '', q)
    asks_people = re.search(r'\b(?:pessoas|pacientes|cidadaos)\s+(?:distint\w*|unic\w*|diferentes)', q)
    if not asks_people or 'covid-19-vacinacao' not in datasets:
        return False
    if len(datasets) > 1 and not re.search(r'vacin|imuniz', q):
        return False
    return True


def person_count_limitation(question, datasets):
    if not asks_distinct_people(question, datasets):
        return None
    schema = json.loads(load_metadata('covid-19-vacinacao'))
    columns = schema.get('colunas_principais', schema.get('columns', {}))
    key = schema.get('entity_identifiers', {}).get('person')
    if not key or key not in columns:
        return ('Não há uma chave de pessoa documentada nos metadados de vacinação para '
                'deduplicar pacientes. Idade, data de nascimento e registros de doses não '
                'substituem esse identificador. A existência física de paciente_id, sem '
                'verificação de seu significado e qualidade, não garante essa contagem.')
    return None


def requires_nonempty_residence(question, datasets):
    return 'covid-19-vacinacao' in datasets and re.search(
        r'\bufs? de residencia\b[^.;\n]{0,80}(?:diferente da string vazia|nao vazia)', question)


def excludes_empty_uf(condition):
    if isinstance(condition, exp.Paren):
        return excludes_empty_uf(condition.this)
    if isinstance(condition, exp.And):
        return excludes_empty_uf(condition.left) or excludes_empty_uf(condition.right)
    if isinstance(condition, exp.Or):
        return excludes_empty_uf(condition.left) and excludes_empty_uf(condition.right)
    if isinstance(condition, exp.NEQ):
        return any(isinstance(column, exp.Column) and column.name.lower() == 'paciente_endereco_uf'
                   and isinstance(value, exp.Literal) and value.is_string and value.this == ''
                   for column, value in ((condition.left, condition.right), (condition.right, condition.left)))
    return isinstance(condition, exp.Anonymous) and condition.name.lower() == 'notempty' and any(
        isinstance(arg, exp.Column) and arg.name.lower() == 'paciente_endereco_uf'
        for arg in condition.expressions)


def domain_context(question, datasets):
    q=normalize(question)
    instructions=[]
    if re.search(r'\brazao\b', q) and re.search(r'nao (?:em )?percentual', q):
        instructions.append('Escala de razão: numerador / nullIf(denominador, 0), sem fator 100.')
    if re.search(r'(maior|menor) (taxa|percentual|proporcao)', q):
        instructions.append('Calcule numerador e denominador por grupo no mesmo SELECT com countIf e count quando usam a mesma fonte. Compare o extremo da métrica dividida, não da contagem absoluta. Use MAX ou MIN da taxa em subconsulta, sem LIMIT se houver empates.')
    if 'faixa' in q and 'idade' in q:
        instructions.append('Converta unidades por linha, classifique o valor convertido em intervalo e só então agrupe pelo rótulo. Não selecione o extremo de valores individuais.')
    if 'nome do indicador' in q:
        instructions.append('O nome do indicador é o identificador literal do campo contado, não o significado clínico. Em cada ramo use o próprio nome da coluna como rótulo.')
    if 'todos os registros' in q:
        instructions.append('Não acrescente filtros de categoria a uma contagem integral; preserve os filtros explícitos.')
    if 'leitos' in datasets and 'co_ibge' in q:
        instructions.append("CO_IBGE é texto. Para código não vazio use CO_IBGE != '', não CO_IBGE > 0. Se o identificador pedido é UF e código, não acrescente MUNICIPIO ao agrupamento.")
    if 'aaaa-mm' in q:
        instructions.append("Para AAAA-MM use formatDateTime(data, '%Y-%m'), não toYYYYMM.")
    if requires_nonempty_residence(q, datasets):
        instructions.append("Filtre paciente_endereco_uf IS NOT NULL AND paciente_endereco_uf != '' antes de agrupar.")
        if 'todas as ufs' in q and 'zero' in q:
            instructions.append('Preserve todas as UFs com countIf por categoria no mesmo GROUP BY, sem filtrar doses no WHERE.')
    limitation = person_count_limitation(question, datasets)
    if limitation:
        instructions.append(limitation)
    elif asks_distinct_people(question, datasets):
        schema = json.loads(load_metadata('covid-19-vacinacao'))
        key = schema['entity_identifiers']['person']
        instructions.append(f'Pessoas distintas são identificadas por {key}. Use COUNT(DISTINCT nullIf(trimBoth({key}), \'\')). Idade não identifica pessoas. Pelo menos uma dose significa qualquer aplicação registrada: não filtre tipos de dose sem solicitação explícita.')
    if 'covid-19-vacinacao' in datasets and 'ibge' in q:
        instructions.append('Código IBGE de residência: paciente_endereco_coIbgeMunicipio. Não substitua pelo nome paciente_endereco_nmMunicipio.')
    if 'surtos-srag' in datasets:
        instructions.append('Códigos positivos de município/CNES significam > 0, não teste laboratorial positivo. Não filtre pcr_sars2 sem pedido explícito de positividade para SARS-CoV-2.')
    if re.search(r'colunas|faixa|espacos', q):
        instructions.append('Nomes pedidos na saída são aliases: declare campo AS nome; não invente campos físicos a partir desses nomes. Faixas etárias exigem CASE/multiIf com os limites solicitados, não agrupamento por idade individual. Remover espaços nas extremidades exige trimBoth(campo), não adicionar espaços aos padrões LIKE.')
    if 'atencao-basica' in datasets and 'municipio' in q:
        instructions.append('Município das UBS: IBGE. NOME identifica a unidade de saúde; não deve ser usado como nome de município nem dividir um total municipal.')
        instructions.append('Identifique o município pelo IBGE disponível; não acrescente NOME à projeção ou faça uma junção para recuperar o nome municipal, pois esse campo nomeia a UBS.')
    if 'leitos' in datasets:
        if 'uti' in q:
            instructions.append('Leitos de UTI cadastrados correspondem às medidas UTI_*_EXIST. Use UTI_*_SUS somente quando a pergunta restringir explicitamente aos leitos SUS; o fato de a fonte ser DataSUS não implica essa restrição.')
        if re.search(r'tipo (?:de|da) unidade',q):
            instructions.append('Dimensão solicitada: DS_TIPO_UNIDADE. Não substituir por TP_GESTAO ou NATUREZA_JURIDICA.')
        if re.search(r'quantos leitos|quantidade de leitos|total de leitos',q):
            instructions.append('Medida solicitada: somar capacidade. COUNT de linhas mede registros, não leitos. Usar a coluna de leitos correspondente ao tipo e ao vínculo SUS pedidos.')
    if 'surtos-srag' in datasets and re.search(r'estado|\buf\b',q):
        instructions.append("SG_UF_NOT contém siglas textuais. Não comparar com 0 nem converter a inteiro. Valores ausentes são tratados por IS NOT NULL e != '', quando a análise exige local identificado.")
    if 'surtos-srag' in datasets and re.search(r'cada um destes sintomas|cada sintoma',q):
        instructions.append('Sintomas são indicadores independentes: agregue cada indicador solicitado com countIf(campo=1). Não agrupe pelos valores dos indicadores nem filtre a base por um único sintoma. Na apresentação em linhas, use rótulo literal por sintoma e UNION ALL; na apresentação em colunas, use uma agregação por indicador.')
    return 'Vinculação da intenção ao domínio:\n'+'\n'.join(instructions) if instructions else ''


def domain_errors(sql, question, datasets):
    tree=parse_one(sql,read='clickhouse')
    q=normalize(question)
    used={c.name.lower() for c in tree.find_all(exp.Column)}
    errors=[]
    if 'leitos' in datasets and 'sem atribuir zero' in q and any(
            isinstance(value, exp.Literal) and value.is_number and value.this in {'0', '0.0'}
            for node in tree.find_all(exp.Coalesce) for value in node.expressions):
        errors.append('Preserve ausência de informação como NULL, não use COALESCE com zero. Use LEFT JOIN com indicador de presença da UF na agregação de leitos.')
    if 'aaaa-mm' in q and any(node.name.lower() == 'toyyyymm' for node in tree.find_all(exp.Anonymous)) and 'formatdatetime' not in sql.lower():
        errors.append("Use formatDateTime(data, '%Y-%m') para apresentar o mês como AAAA-MM.")
    if 'covid-19-vacinacao' in datasets and re.search(r'conte registros de aplicacao|contar registros de vacinacao', q):
        if any(isinstance(count.this, exp.Distinct) and any(
                column.name.lower() == 'paciente_id' for column in count.find_all(exp.Column))
               for count in tree.find_all(exp.Count)) and not asks_distinct_people(question, datasets):
            errors.append('Conte registros de aplicação com COUNT(*), sem deduplicar pessoas.')
    if 'surtos-srag' in datasets and 'todas as linhas no denominador' in q and 'cada linha' in q:
        if any(select.args.get('group') and any(column.name.lower() == 'nu_notific'
               for column in select.args['group'].find_all(exp.Column)) for select in tree.find_all(exp.Select)):
            errors.append('Não agrupe por notificação. Use countIf(condições ligadas por OR) e count(*) sobre todas as linhas.')
    if 'leitos' in datasets and 'co_ibge' in q and 'pelo codigo acompanhado da uf' in q and 'municipio' in used:
        errors.append("Identifique o município por CO_IBGE AS municipio, sem agrupar nem selecionar o nome MUNICIPIO. CO_IBGE é textual: use CO_IBGE != '' para excluir vazios.")
    if 'covid-19-vacinacao' in datasets and 'todos os registros de vacinacao' in q and not re.search(r'primeira dose|segunda dose|reforco|vacina_descricao_dose|[0-9]a? dose', q):
        if any(column.name.lower() == 'vacina_descricao_dose' for where in tree.find_all(exp.Where)
               for column in where.find_all(exp.Column)):
            errors.append('Todos os registros foram solicitados. Remova o filtro de tipo de dose.')
    if requires_nonempty_residence(q, datasets):
        for select in tree.find_all(exp.Select):
            group = select.args.get('group')
            if not group or not any(column.name.lower() == 'paciente_endereco_uf'
                                    for column in group.find_all(exp.Column)):
                continue
            where = select.args.get('where')
            if not where or not excludes_empty_uf(where.this):
                errors.append("Antes de agrupar, aplique paciente_endereco_uf IS NOT NULL AND paciente_endereco_uf != ''.")
            if 'todas as ufs' in q and 'zero' in q and where and any(
                    column.name.lower() == 'vacina_descricao_dose' for column in where.find_all(exp.Column)):
                errors.append('Preserve UFs com contagens zero: use countIf por dose em um único GROUP BY, sem restringir doses no WHERE.')
    limitation = person_count_limitation(question, datasets)
    if limitation:
        errors.append(limitation)
    elif asks_distinct_people(question, datasets):
        schema = json.loads(load_metadata('covid-19-vacinacao'))
        key = schema['entity_identifiers']['person'].lower()
        counts = list(tree.find_all(exp.Count))
        exacts = [n for n in tree.find_all(exp.Anonymous) if n.name.lower() == 'uniqexact']
        counts += exacts
        valid = bool(counts) and all(
            (isinstance(n.this, exp.Distinct) or n in exacts)
            and {c.name.lower() for c in n.find_all(exp.Column)} == {key}
            for n in counts)
        if not valid:
            errors.append(f'Contagem de pessoas distintas exige agregação exata DISTINCT sobre {key}; idade, nascimento e COUNT(*) não identificam pessoas. Não substitua a entidade solicitada.')
        # Inspect predicates, not SELECT aliases or string literals in the question.
        dose_filters = any(c.name.lower() == 'vacina_descricao_dose'
                           for w in tree.find_all(exp.Where, exp.Having)
                           for c in w.find_all(exp.Column))
        specific_dose = re.search(r'primeir|segund|terceir|refor[cç]o|dose unica|vacina_descricao_dose|\b[1-9][ªºa-z]*\s*dose', q)
        if dose_filters and not specific_dose:
            errors.append('Filtro por tipo de dose não solicitado: pessoas com pelo menos uma dose incluem qualquer aplicação registrada. Remova a restrição em vacina_descricao_dose; preserve os filtros de local e período pedidos.')
    if 'leitos' in datasets and re.search(r'\bsomas?\b', q):
        metadata = json.loads(load_metadata('leitos'))
        physical_columns = {name.lower() for name in (metadata.get('colunas_principais') or metadata.get('columns') or {})}
        requested = set(re.findall(r'\b(?:uti|leitos)_[a-z_]+\b', q)) & physical_columns
        summed = {c.name.lower() for agg in tree.find_all(exp.Sum) for c in agg.find_all(exp.Column)}
        for column in sorted(requested - summed):
            errors.append(f'Soma solicitada exige SUM({column}); valores por estabelecimento não representam o total.')
    if 'surtos-srag' in datasets and 'faixa' in q:
        for select in tree.find_all(exp.Select):
            group = select.args.get('group')
            if group is None:
                continue
            projections = {e.alias_or_name.lower(): e.unalias() for e in select.expressions}
            for expression in group.expressions:
                resolved = projections.get(expression.name.lower(), expression) if isinstance(expression, exp.Column) else expression
                age_columns = {c.name.lower() for c in resolved.find_all(exp.Column)}
                if 'nu_idade_n' in age_columns and 'tp_idade' in age_columns and next(resolved.find_all(exp.Div), None) and not any(
                        literal.is_string for literal in resolved.find_all(exp.Literal)) and 'rotulos' in q and 'maior' in q:
                    errors.append('Converta a idade, classifique por intervalo e agrupe pelo rótulo da faixa antes de calcular o máximo.')
                if 'nu_idade_n' in age_columns and not next(resolved.find_all(exp.Case, exp.If), None):
                    if not any(isinstance(n, exp.Anonymous) and n.name.lower() == 'multiif' for n in resolved.walk()):
                        errors.append('Agrupe pelas faixas após classificar a idade; agrupar por idade individual antes do extremo muda a contagem.')
        if 'negativ' in q:
            for comparison in tree.find_all(exp.GT):
                if isinstance(comparison.this, exp.Column) and comparison.this.name.lower() == 'nu_idade_n' and isinstance(comparison.expression, exp.Literal) and comparison.expression.this == '0':
                    errors.append('Excluir idades negativas preserva idade zero: use nu_idade_n >= 0, não > 0.')
    if 'covid-19-vacinacao' in datasets and 'ibge' in q and 'paciente_endereco_coibgemunicipio' not in used:
        errors.append('Código IBGE de residência exige paciente_endereco_coIbgeMunicipio, não nome municipal.')
    if 'surtos-srag' in datasets:
        for first, second in re.findall(r'\b(\w*pcr\w*)\s*=\s*1\s+ou\s+(\w*pcr\w*)\s*=\s*1\b', q):
            if not {first, second}.issubset(used):
                errors.append(f'Use os dois indicadores solicitados: {first} = 1 OR {second} = 1.')
    if 'surtos-srag' in datasets and 'pcr_sars2' in used and not re.search(r'pcr_sars2|sars|covid|coronavirus', q):
        errors.append('Filtro laboratorial PCR_SARS2 não solicitado. Código positivo de município/CNES significa > 0, não exame positivo.')
    if datasets == ['atencao-basica'] and re.search(r'(?:por|cada) municipio',q) and not re.search(r'\bnome\b|por unidade|cada unidade',q):
        for group in tree.find_all(exp.Group):
            if any(c.name.lower()=='nome' for c in group.find_all(exp.Column)):
                errors.append('NOME identifica a UBS, não o município. Para totais por município, agrupe pelo código IBGE; não subdivida pelo nome da unidade.')
                break
    if 'leitos' in datasets:
        if re.search(r'tipo (?:de|da) unidade',q) and 'ds_tipo_unidade' not in used:
            errors.append('Tipo de unidade corresponde a DS_TIPO_UNIDADE; TP_GESTAO representa gestão, não tipo de unidade.')
        if re.search(r'quantos leitos|quantidade de leitos|total de leitos',q) and not any(
                c.name.lower().startswith(('leitos_', 'uti_')) for agg in tree.find_all(exp.Sum)
                for c in agg.find_all(exp.Column)):
            errors.append('Quantidade de leitos exige SUM da medida de capacidade solicitada, não COUNT de registros ou estabelecimentos.')
    if 'atencao-basica' in datasets and re.search(r'ubs (?:diferentes|distintas)|cada (?:ubs|unidade) uma vez',q):
        for count in tree.find_all(exp.Count, exp.Anonymous):
            if isinstance(count,exp.Anonymous) and count.name.lower() not in ('uniqexact','countdistinct'):
                continue
            if any(c.name.lower()=='nome' for c in count.find_all(exp.Column)):
                errors.append('UBS distintas devem ser contadas pelo CNES; nomes de unidades podem se repetir.')
                break
    if 'leitos' in datasets and 'uti' in q and re.search(r'cada modalidade|modalidades de uti',q):
        modalities={'adult':'UTI_ADULTO','pediatric':'UTI_PEDIATRICO','neonatal':'UTI_NEONATAL',
                    'coronarian':'UTI_CORONARIANA','queimad':'UTI_QUEIMADO'}
        suffix='_SUS' if re.search(r'uti (?:destinad\w+ ao |do )?sus',q) else '_EXIST'
        for term,column in modalities.items():
            if term in q and (column+suffix).lower() not in used:
                errors.append('Modalidade de UTI solicitada exige soma de '+column+suffix+'; não filtre DS_TIPO_UNIDADE por nomes de UTI.')
    if 'surtos-srag' in datasets and re.search(r'cada um destes sintomas|cada sintoma',q):
        symptoms={'febre','tosse','garganta','dispneia','diarreia','vomito'}
        for group in tree.find_all(exp.Group):
            if any(c.name.lower() in symptoms for c in group.find_all(exp.Column)):
                errors.append('Conte cada sintoma separadamente com countIf(indicador=1); GROUP BY dos indicadores produz combinações, não os totais por sintoma.')
                break
    return errors
