"""Evaluate bounded clarification dialogues with a scripted user, not reference feedback."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import time

from .accuracy import (ROOT, client_and_ask, digest, json_safe, score, serial,
                       snapshot, write_new)
from backend.services.refinement_state import normalized, scripted_answer


TOPICS = {
    'periodo': r'periodo|data|competencia|temporal|quando|meses|qual mes|qual ano|historico',
    'local': r'localidade|qual local|quais locais|regiao|territorio|todos os estados|qual estado|quais estados|qual municipio|quais municipios|todo o brasil|geografico',
    'geografia': r'residencia|local de notificacao|local de aplicacao|agrupar por municipio',
    'municipio': r'codigo ibge|identificar os municipios|codigo municipal|municipios homonimos',
    'unidade': r'medida|unidade de contagem|pessoas distintas|cidadaos distintos|o que .*contar|doses ou|registros ou|leitos .*ou|quais leitos|qual tipo de leito|duplicad',
    'empate': r'empat',
    'calculo': r'como .*calcul|denominador|porcentagem|percentual|razao|proporcao|correlacao|diferenca|mediana|o que .*alto',
    'idade': r'faixas? etaria|intervalos? de idade|grupos? de idade',
    'criterio': r'criterio|filtro adicional|quais filtros|qual vacina|ativas|coordenadas|sintomas|comorbidades|agentes|testes|pcr|natureza juridica|tipo de gestao|ausencia de|sem dados',
}


def conversational_reply(facts, questions):
    selected = {}
    for question in questions:
        for topic, pattern in TOPICS.items():
            if topic in facts and re.search(pattern, normalized(question)):
                selected[topic] = facts[topic]
    return selected


def dialogue(case, model, call, max_turns=4, checkpoint=lambda result: None, confirm_check=None):
    natural = 'facts' in case
    result = {'id': case['id'], 'original_question': case['original_question'],
              'simulated_clarification': case.get('clarification_answer'), 'turns': [],
              'confirmation_source': 'scripted_user', 'response': {}, 'status': 'running'}
    request = dict(question=case['original_question'], model=model, refinement_enabled=True)
    started = time.monotonic()
    seen = set()
    confirmation_repairs = 0
    restated = False
    for turn in range(max_turns + 1):
        if turn == max_turns and not request.get('confirm_refined_question'):
            result['status'] = 'turn_limit'
            break
        entry = {'request': dict(request)}
        print(f"  Turno {turn + 1}: " + (
            'confirmação automática' if request.get('confirm_refined_question') else
            request.get('clarification_answer', request['question'])), flush=True)
        result['turns'].append(entry)
        checkpoint_result = lambda: checkpoint(result)
        checkpoint_result()
        try:
            response = call(request)
        except Exception as exc:
            entry['error'] = getattr(exc, 'detail', str(exc))
            entry['error_type'] = type(exc).__name__
            entry['generation_diagnostics'] = getattr(exc, 'generation_diagnostics', [])
            entry['causes'] = []
            cause = exc.__cause__
            while cause is not None and len(entry['causes']) < 5:
                entry['causes'].append({'type': type(cause).__name__, 'message': str(cause)})
                cause = cause.__cause__
            print('  Erro: ' + json.dumps(entry['error'], ensure_ascii=False), flush=True)
            for cause in entry['causes']:
                print(f"  Causa: {cause['type']}: {cause['message']}", flush=True)
            result['status'] = 'request_error'
            break
        entry['response'] = response
        print('  Estado: ' + str(response.get('status', response.get('success'))), flush=True)
        if response.get('refined_question'):
            print('  Proposta: ' + response['refined_question'], flush=True)
        for question in response.get('clarification_questions', []):
            print('  Esclarecimento: ' + question, flush=True)
        if response.get('sql'):
            print('  SQL: ' + response['sql'], flush=True)
        checkpoint_result()
        if request.get('confirm_refined_question'):
            result['response'] = response
            result['status'] = 'executed' if response.get('success') else 'execution_failed'
            break
        status = response.get('status')
        if status == 'unsupported' and (natural or restated or turn > 0 or not response.get('refinement_session_id')):
            result['status'] = 'unsupported'
            break
        sid = response.get('refinement_session_id')
        if not sid:
            result['status'] = 'invalid_refinement_response'
            break
        request = dict(question=case['original_question'], model=model,
                       refinement_enabled=True, refinement_session_id=sid)
        if status == 'unsupported':
            request['clarification_answer'] = case['clarification_answer']
            entry['scripted_action'] = 'restate_after_unsupported'
            restated = True
            continue
        if status == 'ready_for_confirmation':
            if not response.get('refined_question') or response.get('clarification_questions'):
                result['status'] = 'invalid_refinement_response'
                break
            if confirm_check:
                try:
                    review_case = case
                    if natural:
                        review_case = {'original_question': case['original_question'],
                                       'answers': [step['request']['clarification_answer'] for step in result['turns']
                                                   if 'clarification_answer' in step['request']]}
                    candidate = response['refined_question']
                    if natural and response.get('semantic_plan'):
                        candidate += '\nPlano proposto para conferência (não é fala do usuário): ' + json.dumps(
                            response['semantic_plan'], ensure_ascii=False)
                    review = confirm_check(review_case, candidate)
                except Exception as exc:
                    if (not natural and not restated and isinstance(exc, ValueError)
                            and str(exc).startswith('Evidence must be a literal excerpt')):
                        entry['confirmation_error'] = str(exc)
                        entry['confirmation_diagnostics'] = getattr(exc, 'generation_diagnostics', [])
                        entry['scripted_action'] = 'restate_after_invalid_evidence'
                        request['clarification_answer'] = case['clarification_answer']
                        restated = True
                        continue
                    result['confirmation_error'] = str(exc)
                    result['confirmation_diagnostics'] = getattr(exc, 'generation_diagnostics', [])
                    result['status'] = 'confirmation_review_error'
                    break
                entry['scripted_confirmation_review'] = review
                if not review['preserved']:
                    if not natural and review.get('action') == 'repair' and confirmation_repairs == 0:
                        evidence = [i['evidence'] for i in review.get('issues', [])
                                    if i['kind'] == 'missing_in_proposal' and i.get('evidence')
                                    and i['evidence'] in case['clarification_answer']]
                        if evidence:
                            request['clarification_answer'] = ('Complementando meu pedido, preserve também: '
                                                               + '\n'.join(dict.fromkeys(evidence)))
                            confirmation_repairs += 1
                            continue
                    result['status'] = 'confirmation_rejected'
                    break
            request['confirm_refined_question'] = True
        elif status == 'clarification_required':
            questions = response.get('clarification_questions') or []
            fingerprint = tuple(sorted(' '.join(q.casefold().split()) for q in questions))
            if not fingerprint or fingerprint in seen:
                result['status'] = 'no_progress'
                break
            seen.add(fingerprint)
            if natural:
                selected = conversational_reply(case['facts'], questions)
                entry['unmatched_questions'] = [question for question in questions
                                               if not conversational_reply(case['facts'], [question])]
                entry['answered_topics'] = list(selected)
                reply = ' '.join(selected.values()) or None
            else:
                reply = scripted_answer(case['clarification_answer'], questions)
            if reply is None:
                result['status'] = 'scripted_answer_unavailable'
                break
            request['clarification_answer'] = reply
        else:
            result['status'] = 'invalid_refinement_response'
            break
    else:
        result['status'] = 'turn_limit'
    result['elapsed_seconds'] = round(time.monotonic() - started, 3)
    checkpoint(result)
    return result


def resume_run(saved, planned, cases):
    for key in ('protocol', 'model', 'strategy', 'reference_sha256', 'cases_sha256', 'max_turns'):
        if saved.get(key) != planned[key]:
            raise ValueError(f'Retomada incompatível: {key}')
    completed = saved['results']
    if [row['id'] for row in completed] != [case['id'] for case in cases[:len(completed)]]:
        raise ValueError('Ordem de casos incompatível com o roteiro')
    if saved.get('summary') or any('assessment' not in row for row in completed):
        raise ValueError('Parcial inconsistente ou já concluído')
    saved.setdefault('interruptions', []).append({'resumed_at': planned['started_at'],
                                                  'discarded_dialogue': saved.get('in_progress')})
    saved['in_progress'] = None
    return saved


def replace_checkpoint(temporary, partial):
    for delay in (0.1, 0.2, 0.4, 0.8, 1.6, 3.2, None):
        try:
            temporary.replace(partial)
            return
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', default=str(Path(__file__).with_name('refinement_cases_5.json')))
    parser.add_argument('--references', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--model', default='qwen2.5-coder:7b')
    parser.add_argument('--case-id', type=int, help='Executa somente o caso indicado no roteiro.')
    parser.add_argument('--max-turns', type=int, default=4)
    parser.add_argument('--allow-draft', action='store_true')
    parser.add_argument('--conversational', action='store_true')
    parser.add_argument('--semantic', action='store_true',
                        help='C5: a LLM estrutura a análise antes da confirmação.')
    parser.add_argument('--structured', action='store_true',
                        help='Estrutura o pedido confirmado antes do Text-to-SQL (requer --conversational).')
    parser.add_argument('--resume', action='store_true', help='Reinicia o caso interrompido do mesmo protocolo.')
    args = parser.parse_args()
    if args.semantic and (not args.conversational or args.structured):
        parser.error('--semantic requer --conversational e não pode ser usado com --structured')
    if args.structured and not args.conversational:
        parser.error('--structured exige --conversational')
    if not 1 <= args.max_turns <= 8:
        parser.error('--max-turns deve estar entre 1 e 8')
    target = Path(args.output)
    partial = Path(str(target) + '.partial.json')
    if target.exists() or (partial.exists() and not args.resume):
        raise FileExistsError('Escolha um novo nome de saída; há resultados preservados.')
    script = json.loads(Path(args.cases).read_text(encoding='utf-8'))
    cases = script['cases']
    if args.case_id is not None:
        cases = [case for case in cases if case['id'] == args.case_id]
    if not cases or len({c['id'] for c in cases}) != len(cases):
        raise ValueError('Casos vazios ou IDs repetidos')
    for case in cases:
        if args.conversational:
            if (set(case) != {'id', 'original_question', 'facts'} or not case['original_question'].strip()
                    or not case['facts'] or not set(case['facts']) <= TOPICS.keys()
                    or not all(isinstance(text, str) and text.strip() for text in case['facts'].values())):
                raise ValueError('Roteiro conversacional inválido')
            continue
        if set(case) != {'id', 'original_question', 'clarification_answer'}:
            raise ValueError('O roteiro deve conter apenas ID, pergunta original e esclarecimento.')
        if not all(0 < len(case[k]) <= 4000 for k in ('original_question', 'clarification_answer')):
            raise ValueError('Perguntas e esclarecimentos devem ter de 1 a 4000 caracteres.')
    bundle = json.loads(Path(args.references).read_text(encoding='utf-8'))
    checksum = bundle.pop('integrity_sha256', None)
    if not bundle.get('ready') or digest(bundle) != checksum:
        raise ValueError('Pacote de referências inválido')
    refs = {c['id']: c for c in bundle['cases']}
    if args.conversational and any(case['original_question'] != refs[case['id']]['original_question'] for case in cases):
        raise ValueError('Enunciado original divergente da referência')
    selected = [refs[c['id']] for c in cases]
    if any(c['expected_behavior'] != 'answer' for c in selected):
        raise ValueError('Este ensaio exige referências analíticas para todos os casos.')
    if not args.allow_draft and any(c.get('review_status') != 'reviewed' for c in selected):
        raise ValueError('Referências em rascunho: informe --allow-draft para ensaio exploratório.')
    os.environ['SQL_GENERATION_STRATEGY'] = 'llm_first'
    client, _ = client_and_ask()
    from routes.query import AskRequest, ask
    from services.generation_diagnostics import capture
    from services.question_refinement import review_proposal
    before = snapshot(client)
    if before != bundle['snapshot']:
        raise ValueError('Dados diferem do pacote de referências')
    output = dict(started_at=datetime.now(timezone.utc).isoformat(), model=args.model,
                  strategy='llm_first', protocol='scripted_refinement_v11',
                  reference_sha256=checksum, cases_sha256=digest(cases), max_turns=args.max_turns,
                  script_description=script.get('description'),
                  protocol_limitations=script.get('limitations', []),
                  intent_review_notes=script.get('intent_review_notes', {}),
                  valid_for_claims=False, results=[], in_progress=None)
    if args.conversational:
        output['protocol'] = 'conversational_v4' if args.structured else 'conversational_v3'
    if args.semantic:
        output['protocol'] = 'conversational_v5'
    if args.resume:
        output = resume_run(json.loads(partial.read_text(encoding='utf-8')), output, cases)
    else:
        write_new(partial, output)

    def save(current=None):
        output['in_progress'] = current
        temporary = partial.with_suffix('.tmp')
        temporary.write_text(json.dumps(json_safe(output), ensure_ascii=False, indent=2,
                                        default=serial, allow_nan=False), encoding='utf-8')
        replace_checkpoint(temporary, partial)

    def call(payload):
        with capture() as diagnostics:
            try:
                response = ask(AskRequest(**payload, conversational_refinement=args.conversational,
                                          structure_confirmed_request=args.structured,
                                          semantic_structuring=args.semantic))
            except Exception as exc:
                exc.generation_diagnostics = list(diagnostics)
                raise
        response['generation_diagnostics'] = diagnostics
        return response

    for case in cases[len(output['results']):]:
        print(f"Q{case['id']:02}: iniciando diálogo", flush=True)
        def confirm_check(case, proposed):
            with capture() as diagnostics:
                try:
                    review = review_proposal(args.model, {'current_request': {
                        'original_question': case['original_question'],
                        'user_clarifications_in_order': case['answers'] if args.conversational else [case['clarification_answer']],
                        'review_scope': ('Considere apenas o pedido e as respostas efetivamente dadas no diálogo.'
                                         if args.conversational else 'Compare com o objetivo completo do usuário simulado; não há SQL ou gabarito nesta entrada.')}}, proposed)
                except Exception as exc:
                    exc.generation_diagnostics = list(diagnostics)
                    raise
            review['generation_diagnostics'] = diagnostics
            return review

        result = dialogue(case, args.model, call, args.max_turns, save, confirm_check)
        # Reference SQL/rows are used only after the dialogue has ended.
        result['assessment'] = score(refs[case['id']], result['response'])
        output['results'].append(result)
        save()
        print(f"Q{case['id']:02}: {result['status']} / {result['assessment']['status']}", flush=True)
    output['snapshot_unchanged'] = snapshot(client) == before
    correct = sum(r['assessment'].get('result_correct') is True for r in output['results'])
    output['summary'] = dict(total=len(cases), correct=correct,
        execution_accuracy=correct / len(cases) if output['snapshot_unchanged'] else None,
        execution_attempts=sum(r['status'] in {'executed', 'execution_failed'} for r in output['results']),
        stopped_before_execution=sum(r['status'] not in {'executed', 'execution_failed'} for r in output['results']),
        operational_successes=sum(bool(r['response'].get('success')) for r in output['results']),
        dialogue_statuses=dict(Counter(r['status'] for r in output['results'])))
    if args.conversational:
        output['summary']['with_clarification'] = sum(
            any('clarification_answer' in turn['request'] for turn in row['turns'])
            for row in output['results'])
    if args.semantic:
        output['summary']['semantic_clarifications'] = sum(
            bool((turn.get('response', {}).get('semantic_plan') or {}).get('duvidas'))
            for row in output['results'] for turn in row['turns'])
        output['summary']['confirmed_plans'] = sum(
            bool(row['response'].get('analytical_specification')) for row in output['results'])
    save()
    write_new(target, output)
    print(json.dumps(output['summary'], ensure_ascii=False, indent=2))
    if not output['snapshot_unchanged']:
        raise RuntimeError('Dados alterados durante o ensaio; comparação inválida')


if __name__ == '__main__':
    main()
