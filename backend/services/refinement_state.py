"""Evidence-backed dialogue state and scripted clarification selection."""
import re
import unicodedata


def normalized(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text.casefold())
                   if not unicodedata.combining(c))


TOPICS = {
    'measure': r'pessoa|dose|registro|contagem|unidade|medida|cidada|paciente|cnes|leito|uti\b|ubs|notifica|indicador|pcr',
    'scope': r'periodo|data|local|estado|municip|escopo|populacao|competencia|tempo|conjunto|carregad|\bufs?\b',
    'calculation': r'calculo|percent|denominador|numerador|razao|agrega|agrupa|faixa|indicador',
    'filters': r'filtro|nulo|ausente|vazio|exclu|inclu|negativ|positivo|privad|parceria|estabelecimento|gestao|sus\b',
    'presentation': r'saida|coluna|ordem|orden|empate|formato|apresent|retorn|limite|distribu|regi[aõ]o|regioes|nordeste',
}


def evidence_state(original, answers):
    """Keep literal user evidence, never infer a resolved value from model prose."""
    entries = []
    for turn, text in enumerate([original] + answers):
        for line in text.splitlines():
            line = line.strip().lstrip('- ').strip()
            if not line or line.endswith(':'):
                continue
            entries.append({'turn': turn, 'statement': line,
                            'topics': [key for key, pattern in TOPICS.items()
                                       if re.search(pattern, normalized(line))]})
    return {'evidence': entries, 'policy': 'Evidências literais em ordem temporal. '
            'Tópicos são índices, não prova de completude. Use a correção explícita mais recente; '
            'não reabra escolhas já respondidas. Contradições não resolvidas exigem esclarecimento.'}


def scripted_answer(specification, questions):
    state = evidence_state('', [specification])
    replies = []
    for question in questions:
        topics = {key for key, pattern in TOPICS.items()
                  if re.search(pattern, normalized(question))}
        selected = [e['statement'] for e in state['evidence'] if topics.intersection(e['topics'])]
        replies.extend(selected)
    if replies:
        in_measure = False
        for line in specification.splitlines():
            if line.strip().endswith(':'):
                in_measure = normalized(line.strip()).startswith(('medidas,', 'saida:', 'unidade de contagem:',
                                                                  'selecao e ordenacao:', 'filtros e informacoes ausentes:'))
            elif in_measure and line.strip():
                replies.append(line.strip().lstrip('- '))
    # The request already carries the assistant's questions separately.
    answer = '\n'.join(dict.fromkeys(replies))
    return answer if 0 < len(answer) <= 4000 else None
