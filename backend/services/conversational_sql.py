"""Constraints derived from the confirmed conversation, independent of the evaluator."""
import re

from sqlglot import exp, parse_one

from services.analytical_contract import normalize


def guidance(question):
    text = normalize(question)
    hints = [
        'Preserve o agrupamento inicial e as escolhas posteriores. Não invente datas, categorias ou filtros clínicos.',
        'Projete as dimensões de identificação e as medidas solicitadas, sem colunas auxiliares.',
    ]
    if re.search(r'\b(estado|estados|uf|ufs|municipios?|bairro)\b', text):
        hints.append('Para locais identificados, verifique valores nulos e vazios. Preserve a UF ao identificar cidades por estado e código. Não agrupe homônimos de cidades diferentes.')
    if re.search(r'semanal|mensal|por mes|unico mes', text):
        hints.append("Distinga anos: mostre ano e semana nas séries semanais; para o mês use formatDateTime(data, '%Y-%m').")
    if 'dose' in text:
        hints.append('Contagem de doses inclui repetições de uma mesma pessoa. Total de doses abrange todas as descrições, salvo categorias explicitamente solicitadas.')
    if 'notific' in text or 'srag' in text:
        hints.append('Notificações são registros, sem restrição de classificação final a menos que solicitada. Para sintomas separados, produza uma contagem condicional por indicador positivo, sem agrupar combinações.')
    if 'leitos' in text:
        hints.append('Diferencie leitos de internação, UTI e especialidades. Some as capacidades correspondentes, não tipos de unidade. Identifique a competência nas comparações entre fontes temporais.')
    if 'mediana' in text:
        hints.append('Forme primeiro uma tabela comum com uma linha por entidade. Todas as medianas devem ler essa mesma tabela, nunca as fontes isoladas.')
    return '\n' + '\n'.join(hints)


def violations(sql, question, datasets):
    text = normalize(question)
    tree = parse_one(sql, read='clickhouse')
    fields = {column.name.lower() for column in tree.find_all(exp.Column)}
    filters = list(tree.find_all(exp.Where, exp.Having))
    filtered = {column.name.lower() for clause in filters for column in clause.find_all(exp.Column)}
    errors = []
    if 'covid-19-vacinacao' in datasets:
        if re.search(r'contar (?:as )?doses|total de doses', text) and 'pessoas distintas' not in text:
            for count in tree.find_all(exp.Count, exp.Anonymous):
                distinct = (isinstance(count, exp.Count) and isinstance(count.this, exp.Distinct)
                            or isinstance(count, exp.Anonymous) and count.name.lower() in {'uniqexact', 'countdistinct'})
                if distinct and any(column.name.lower() == 'paciente_id' for column in count.find_all(exp.Column)):
                    errors.append('A unidade é a dose, não a pessoa. Conte registros sem deduplicar pacientes.')
                    break
        if ('total de doses' in text and 'vacina_descricao_dose' in filtered
                and not re.search(r'primeir|segund|terceir|reforco|dose unica|\d+\s*[aªº]?\s*dose|tipo de dose', text)):
            errors.append('Remova a restrição de descrição de dose: o pedido abrange o total de aplicações.')
        if 'codigo do ibge' in text and 'pelo estado' in text and 'paciente_endereco_uf' not in fields:
            errors.append('Identifique cada município pelo código e pela UF de residência, incluindo ambos no agrupamento e na saída.')
    if 'surtos-srag' in datasets:
        if 'classi_fin' in filtered and 'notific' in text and not re.search(r'classifica|confirmad|classi_fin|diagnostico', text):
            errors.append('Não restrinja a classificação final das notificações sem solicitação explícita.')
        if 'semanal' in text and 'sem_not' in fields and not re.search(r'\byear\(|\btoyear\(|\bano\b|%Y|toStartOfWeek', sql, re.I):
            errors.append('Agrupe por ano da notificação e semana epidemiológica, exibindo ambos para não juntar anos distintos.')
        if 'sintoma' in text and 'separadamente' in text:
            indicators = {'febre', 'tosse', 'garganta', 'dispneia', 'diarreia', 'vomito'}
            if any(column.name.lower() in indicators for group in tree.find_all(exp.Group)
                   for column in group.find_all(exp.Column)):
                errors.append('Use uma contagem por sintoma com countIf(indicador = 1), não GROUP BY dos sintomas.')
    if 'leitos' in datasets and 'uti' in text:
        if re.search(r'uti (?:do )?sus', text) and 'leitos_sus' in fields and not any(
                field.startswith('uti_') and field.endswith('_sus') for field in fields):
            errors.append('Leitos de UTI do SUS exigem capacidade de UTI SUS, não todos os leitos SUS.')
        if 'especialidades' in text and 'ds_tipo_unidade' in fields and not any(field.startswith('uti_') for field in fields):
            errors.append('Some separadamente os campos de cada modalidade de UTI, não agrupe por tipo de unidade.')
    if 'todo o periodo' in text and not re.search(r'\b\d{4}\b|ultim[oa]s? \d+|desde|antes de|depois de', text) and any(
            literal.is_string and re.fullmatch(r'\d{4}-\d{2}-\d{2}', literal.this)
            and literal.this != '1970-01-01' for clause in filters for literal in clause.find_all(exp.Literal)):
        errors.append('O período é integral. Não invente datas inicial ou final.')
    return errors
