"""Bounded repair instructions based on validation errors, never reference answers."""
import os


def generation_attempts():
    return max(1, min(4, int(os.getenv('SQL_GENERATION_MAX_ATTEMPTS', '3'))))


def repair_prompt(prompt, history):
    errors = '\n'.join(dict.fromkeys(error for attempt in history for error in attempt['errors']))
    repeated = len(history) > 1 and (history[-1]['sql'] == history[-2]['sql'] or
                                    set(history[-1]['errors']).intersection(history[-2]['errors']))
    hints=[]
    if 'NOT_AN_AGGREGATE' in errors or 'sem GROUP BY' in errors:
        hints.append('Não misture linhas individuais e totais na mesma projeção. Primeiro SELECT apenas das expressões por linha, depois SELECT categoria, count(*) FROM classificados GROUP BY categoria.')
    if 'INVALID_JOIN_ON_EXPRESSION' in errors:
        hints.append('Não repita a junção na subconsulta de extremo. Defina uma CTE com o resultado por grupo e compare a métrica com (SELECT MAX(metrica) FROM grupos) ou MIN conforme o pedido.')
    if 'ORDER BY apenas' in errors:
        hints.append('Um filtro de elegibilidade não seleciona o extremo. Calcule a métrica na CTE de grupos elegíveis e filtre pelo extremo dessa mesma CTE.')
    if repeated:
        hints.append('O mesmo problema persistiu. Recomece a partir do pedido, sem copiar a consulta anterior. '
                     'Separe seleção, cálculo por grupo e comparação final em etapas distintas.')
    if 'não multiplique por 100' in errors:
        hints.append('Use apenas numerador / nullIf(denominador, 0). Remova 100 e 100.0 da expressão.')
    if 'faixa' in errors.lower():
        hints.append('Primeira CTE: converta a unidade sem contar. Segunda: calcule o rótulo por intervalo. '
                     'Só depois faça GROUP BY do rótulo, conte e compare os totais.')
    if 'tipo de dose' in errors:
        hints.append('Não use restrição de categoria ou dose no WHERE nem dentro da agregação quando o escopo for integral.')
    if 'Unrecognized token' in errors or 'SYNTAX_ERROR' in errors:
        hints.append('Corrija primeiro o trecho indicado pelo erro de sintaxe do ClickHouse. '
                     'Identificadores com acentos ou espaços precisam de crases na definição '
                     'e nas referências. Preserve a grafia dos campos e aliases, os valores '
                     'literais e os filtros; não altere categorias para corrigir um identificador.')
    if 'LIMIT' in errors:
        hints.append('Remova LIMIT e filtre a métrica agregada pelo máximo/mínimo global em subconsulta; mantenha todos os empates.')
    if 'Tabelas selecionadas ausentes' in errors or 'CTE oculta tabela física' in errors:
        hints.append('Cada base selecionada deve participar com sua própria tabela física. Não nomeie uma CTE com nome de tabela física, pois isso oculta a tabela. CNES de leitos não representa o cadastro de UBS.')
    if 'pré-agregação' in errors or 'Campo solicitado ausente: uf' in errors:
        hints.append('Releia as expressões de chave normalizada nos relacionamentos. Copie essas expressões para as CTEs correspondentes, agrupe pelas chaves e junte seus aliases. Não use campos de outra tabela para evitar a conversão.')
    if 'NOME' in errors and ('IBGE' in prompt or 'ibge' in prompt) and 'UBS' in prompt:
        hints.append('NOME identifica a UBS, não o município. Para totais municipais, remova NOME da projeção e do agrupamento; identifique o município pelo IBGE. Não junte a tabela novamente para obter NOME.')
    if 'cada sintoma' in errors:
        hints.append('Cada indicador solicitado precisa de sua própria contagem condicional com valor 1. Não projete o indicador bruto junto das agregações; se apresentar linhas, projete um rótulo literal em cada ramo UNION ALL.')
    if 'NO_COMMON_TYPE' in errors or 'é textual' in errors:
        hints.append('Há comparação ou junção entre tipos incompatíveis. Siglas de UF são texto: '
                     'para excluir ausência use IS NOT NULL e != string vazia, não > 0. '
                     'Códigos numéricos de UF exigem correspondência documentada antes de juntar com siglas; '
                     'converter ambos para texto não estabelece essa correspondência.')
    if any(term in errors.lower() for term in ('aggregate', 'agrega', 'countif')):
        hints.append('countIf(condição) já é uma agregação: não envolva em SUM. Para MAX de totais, '
                     'calcule os totais em uma CTE e MAX em outro nível. Use aliases distintos dos campos físicos.')
    if 'JOIN' in errors or 'join' in errors:
        hints.append('Use ON somente para as chaves autorizadas. Compare com extremos ou medianas no WHERE '
                     'via (SELECT valor FROM resumo), sem JOIN adicional ou referência externa à CTE escalar.')
        hints.append('Projete a chave em cada CTE participante e dê aliases diferentes às fontes. '
                     'Se numerador e denominador vêm da mesma base, prefira agregações condicionais '
                     'em uma única CTE por grupo, evitando autojunções desnecessárias.')
    if 'Coluna não autorizada' in errors or 'UNKNOWN_IDENTIFIER' in errors:
        hints.append('Use apenas campos do esquema apresentado. Um nome conceitual não cria uma coluna física. '
                     'Valores de CTE escalar fora do FROM exigem (SELECT alias FROM cte).')
    if 'parent scope' in errors or 'UNSUPPORTED_METHOD' in errors:
        hints.append('Uma subconsulta não pode usar um alias calculado apenas no SELECT externo. '
                     'Calcule a métrica em uma CTE própria e leia essa mesma CTE tanto na consulta final '
                     'quanto em SELECT MAX(metrica) ou MIN(metrica).')
    if 'quantileExactInclusive' in errors:
        hints.append('A função paramétrica quantileExactInclusive não foi aceita pelo analisador SQL. '
                     'Para mediana com média dos dois centrais, use arraySort(groupArray(medida)) '
                     'em CTE escalar e selecione o elemento central ou a média dos dois centrais conforme '
                     'length do array. Calcule sobre o universo comum após as junções, antes dos cortes; '
                     'não aninhe a mediana diretamente sobre COUNT/SUM no mesmo nível.')
    if 'Modalidade de UTI' in errors:
        hints.append('Cada modalidade solicitada é uma medida própria: some diretamente a coluna indicada '
                     'na mensagem de validação. Não filtre tipo de estabelecimento para selecionar essas medidas.')
    if 'razão' in errors and 'Percentual exige' not in errors:
        hints.append('Calcule as contagens condicionais no mesmo universo e divida na ordem pedida, '
                     'sem GROUP BY da categoria que separaria numerador e denominador. Razão não é percentual.')
    tail=[]
    if history and not repeated:
        tail.append(f"Tentativa {len(history)}:\n{history[-1]['sql']}")
    return (prompt + '\nReescreva a consulta completa preservando todos os requisitos da pergunta. '
            'Não repita as estruturas rejeitadas. Não remova uma medida ou filtro para eliminar o erro.\n'
            + '\n'.join(tail) + '\nErros acumulados a evitar:\n' + errors + '\nOrientações de correção:\n' + '\n'.join(hints)
            + '\nRetorne somente SQL completo.')
