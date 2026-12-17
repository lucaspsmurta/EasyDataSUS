import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from routes.query import AskRequest, ask
from services import question_refinement as refinement


def proposal(status='ready_for_confirmation'):
    return {
        'status': status, 'question': 'Quantas pessoas distintas foram vacinadas no RJ em janeiro de 2026?',
        'questions': ['Pessoas ou doses? Qual local e período?'] if status == 'clarification_required' else [],
        'explanation': 'Escopo informado pelo usuário.',
        'quality': {name: {'status': 'pass', 'reason': 'Definido no pedido.'}
                    for name in refinement.Quality.model_fields},
    }


class RefinementTests(unittest.TestCase):
    def test_semantic_plan_requires_answer_then_confirmation(self):
        original = 'Qual a participação dos atendimentos concluídos?'
        candidate = proposal()
        candidate['question'] = original
        plan = dict(objetivo=original, unidade='atendimento', operacao='percentual',
                    medidas=['participação'], numerador='concluídos', denominador=None,
                    agrupamentos=[], periodo_por_fonte=[], filtros=[], integracao=None,
                    selecao_e_empates=None, saida=['percentual'], duvidas=['Qual o denominador?'])
        complete = dict(plan, denominador='todos os atendimentos', duvidas=[])
        self.provider.generate.side_effect = [json.dumps(value) for value in (candidate, plan, candidate, complete)]
        first = ask(AskRequest(question=original, refinement_enabled=True,
                               conversational_refinement=True, semantic_structuring=True))
        self.assertEqual(first['clarification_questions'], plan['duvidas'])
        args = dict(question=original, refinement_enabled=True,
                    refinement_session_id=first['refinement_session_id'])
        with self.assertRaises(HTTPException):
            ask(AskRequest(**args, confirm_refined_question=True))
        pending = ask(AskRequest(**args, clarification_answer='Todos os atendimentos.'))
        self.assertEqual(pending['semantic_plan'], complete)
        self.execute.assert_not_called()
        final = ask(AskRequest(**args, confirm_refined_question=True))
        self.assertEqual(self.provider.generate.call_count, 4)
        self.assertEqual(final['analytical_specification']['semantic_plan'], complete)
        self.assertEqual(self.execute.call_args.kwargs['specification']['semantic_plan'], complete)

    def test_missing_denominator_cannot_auto_confirm(self):
        plan = dict(objetivo='Calcular taxa', unidade=None, operacao='razao',
                    medidas=['taxa'], numerador='total', denominador=None, agrupamentos=[],
                    periodo_por_fonte=[], filtros=[], integracao=None, selecao_e_empates=None,
                    saida=['taxa'], duvidas=[])
        self.provider.generate.side_effect = [json.dumps(value) for value in (proposal(), plan)]
        pending = ask(AskRequest(question='Qual a participação?', refinement_enabled=True,
                                 conversational_refinement=True, semantic_structuring=True))
        self.assertEqual(pending['status'], 'clarification_required')
        self.assertIn('base para o cálculo', pending['clarification_questions'][0])
        self.execute.assert_not_called()

    def test_structuring_uses_only_confirmed_text_and_persists_across_turns(self):
        original = 'Qual a diferença entre vendas e devoluções por região?'
        initial = ask(AskRequest(question=original, refinement_enabled=True,
                                 conversational_refinement=True, structure_confirmed_request=True))
        continuation = dict(question=original, refinement_enabled=True,
                            refinement_session_id=initial['refinement_session_id'])
        answer = 'Quero vendas menos devoluções. Considere todo o período.'
        pending = ask(AskRequest(**continuation, clarification_answer=answer))
        self.assertNotIn('analytical_specification', pending)
        self.execute.assert_not_called()
        result = ask(AskRequest(**continuation, confirm_refined_question=True))
        plan = result['analytical_specification']
        self.assertEqual(plan['statements'], [original, 'Quero vendas menos devoluções.', 'Considere todo o período.'])
        self.assertEqual(plan['sections']['periodo_por_fonte'], [3])
        self.assertEqual(plan['sections']['agrupamento'], [1])
        self.assertEqual(result['executed_question'], pending['refined_question'])
        self.assertEqual(plan, self.execute.call_args.kwargs['specification'])

    def test_conversation_preserves_grouping_and_single_line_reply(self):
        original = 'Qual a diferença entre vendas e devoluções por região?'
        first = ask(AskRequest(question=original, refinement_enabled=True, conversational_refinement=True))
        self.assertEqual(first['status'], 'clarification_required')
        self.assertIn('calcular', first['clarification_questions'][0])
        self.provider.generate.assert_not_called()
        reply = 'Subtraia as devoluções das vendas.'
        result = ask(AskRequest(question=original, refinement_enabled=True,
                               refinement_session_id=first['refinement_session_id'], clarification_answer=reply))
        self.assertIn(original, result['refined_question'])
        self.assertIn(reply, result['refined_question'])
        self.execute.assert_not_called()

    def test_analytical_questions_avoid_reopening_explicit_choices(self):
        self.assertFalse(refinement.analytical_questions('Quantas escolas têm bairro informado?'))
        self.assertTrue(refinement.analytical_questions('Quantas escolas por bairro?'))
        self.assertTrue(refinement.analytical_questions('Qual a evolução semanal de atendimentos?'))
        self.assertFalse(refinement.analytical_questions('Qual a evolução semanal de atendimentos em 2025?'))
        self.assertFalse(refinement.analytical_questions('Qual percentual de vendas sobre o total?'))
        self.assertFalse(refinement.analytical_questions('Quantas pessoas por faixa etária de 0 a 18 e acima de 18?'))
        self.assertTrue(refinement.analytical_questions('Quais municípios possuem mais lojas?'))

    def setUp(self):
        refinement._sessions.clear()
        self.consolidate = patch('services.question_refinement.consolidate_request',
                                return_value='Pedido consolidado com os esclarecimentos.').start()
        self.review = patch('services.question_refinement.review_proposal', return_value={'preserved': True, 'reason': 'Pedido preservado.', 'questions': []}).start()
        self.provider = patch('services.question_refinement.get_llm').start().return_value
        self.provider.generate.return_value = json.dumps(proposal())
        self.execute = patch('routes.query._ask', return_value={
            'success': True, 'data': [[3]], 'sql_generation_mode': 'llm'}).start()
        self.person_check = patch('services.question_refinement.person_count_limitation', return_value=None).start()
        self.context = patch('services.question_refinement.metadata_context', return_value={}).start()
        self.env = patch.dict(os.environ, {'QUESTION_REFINEMENT_ENABLED': 'false'})
        self.env.start()
        self.addCleanup(patch.stopall)
        self.addCleanup(self.env.stop)

    def call(self, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return ask(AskRequest(question='Quantos cidadãos foram vacinados?',
                                  model='qwen2.5-coder:7b', **kwargs))

    def test_disabled_preserves_direct_execution(self):
        self.call(refinement_enabled=False)
        self.execute.assert_called_once()
        self.provider.generate.assert_not_called()

    def test_refinement_timeout_default_and_override(self):
        with patch.dict(os.environ):
            os.environ.pop('QUESTION_REFINEMENT_TIMEOUT', None)
            self.call(refinement_enabled=True)
        self.assertEqual(self.provider.generate.call_args.kwargs['timeout_s'], 600)
        self.assertEqual(self.provider.generate.call_args.kwargs['max_retries'], 1)
        with patch.dict(os.environ, {'QUESTION_REFINEMENT_TIMEOUT': '240'}):
            self.call(refinement_enabled=True)
        self.assertEqual(self.provider.generate.call_args.kwargs['timeout_s'], 240)
        self.execute.assert_not_called()

    def test_default_is_disabled(self):
        self.call()
        self.execute.assert_called_once()
        self.provider.generate.assert_not_called()

    def test_request_false_overrides_global_flag(self):
        with patch.dict(os.environ, {'QUESTION_REFINEMENT_ENABLED': 'true'}):
            self.call(refinement_enabled=False)
        self.provider.generate.assert_not_called()

    def test_global_flag_activates(self):
        with patch.dict(os.environ, {'QUESTION_REFINEMENT_ENABLED': 'true'}):
            result = self.call()
        self.assertEqual(result['status'], 'ready_for_confirmation')
        self.execute.assert_not_called()

    def test_multiturn_confirmation_executes_exact_candidate_once(self):
        self.provider.generate.side_effect = [json.dumps(proposal('clarification_required')),
                                              json.dumps(proposal())]
        first = self.call(refinement_enabled=True)
        sid = first['refinement_session_id']
        second = self.call(refinement_enabled=True, refinement_session_id=sid,
                           clarification_answer='Pessoas distintas no RJ em janeiro de 2026.')
        self.execute.assert_not_called()
        self.assertEqual('ready_for_confirmation', second['status'])
        final = self.call(refinement_enabled=True, refinement_session_id=sid,
                          confirm_refined_question=True)
        sent = self.execute.call_args.args[0]
        self.assertEqual(sent.question, second['refined_question'])
        self.assertEqual(sent.original_question, first['original_question'])
        self.assertEqual(len(sent.confirmed_clarifications), 1)
        self.assertEqual(final['executed_question'], sent.question)
        self.assertEqual(self.provider.generate.call_count, 2)
        with self.assertRaises(HTTPException):
            self.call(refinement_enabled=True, refinement_session_id=sid, confirm_refined_question=True)
        self.assertEqual(self.execute.call_count, 1)

    def test_incomplete_cannot_be_confirmed(self):
        self.provider.generate.return_value = json.dumps(proposal('clarification_required'))
        first = self.call(refinement_enabled=True)
        with self.assertRaises(HTTPException):
            self.call(refinement_enabled=True, refinement_session_id=first['refinement_session_id'],
                      confirm_refined_question=True)
        self.execute.assert_not_called()

    def test_accumulated_answers_replace_stale_assistant_assessment_in_prompt(self):
        initial = proposal('clarification_required')
        initial['explanation'] = 'A pergunta não informa pessoas ou doses.'
        self.provider.generate.return_value = json.dumps(initial)
        first = self.call(refinement_enabled=True)
        sid = first['refinement_session_id']
        answers = [
            'Pessoas distintas, todo o período e todas as localidades disponíveis, sem outros filtros.',
            'Correção: apenas residentes no RJ, mantendo todo o período disponível.',
        ]
        for answer in answers:
            updated = proposal('clarification_required')
            updated['questions'] = ['Esclareça este detalhe: ' + answer]
            self.provider.generate.return_value = json.dumps(updated)
            self.call(refinement_enabled=True, refinement_session_id=sid,
                      clarification_answer=answer)
        prompt = self.provider.generate.call_args.args[0]
        payload, _ = json.JSONDecoder().raw_decode(prompt.split('ENTRADA:\n', 1)[1])
        self.assertEqual(payload['current_request']['user_clarifications_in_order'], answers)
        self.assertEqual(payload['current_request']['latest_clarification'], answers[-1])
        self.assertEqual(payload['current_request']['original_question'], first['original_question'])
        self.assertNotIn(initial['explanation'], prompt)
        self.assertNotIn('conversation', payload)
        self.assertTrue(payload['current_request']['decision_state']['evidence'])
        self.execute.assert_not_called()

    def test_detailed_reply_preserves_separate_time_scopes_until_confirmation(self):
        self.provider.generate.side_effect = [json.dumps(proposal('clarification_required')),
                                              json.dumps(proposal())]
        first = self.call(refinement_enabled=True)
        answer = 'Compare notificações em todo o período.\nUse leitos da competência mais recente.'
        result = self.call(refinement_enabled=True, refinement_session_id=first['refinement_session_id'],
                           clarification_answer=answer)
        self.assertIn(answer, result['refined_question'])
        self.assertIn(first['original_question'], result['refined_question'])
        self.assertNotIn(first['clarification_questions'][0], self.provider.generate.call_args.args[0])
        self.assertEqual(self.review.call_args.args[2], result['refined_question'])
        self.execute.assert_not_called()

    def test_repeated_questions_are_reassessed_without_automatic_execution(self):
        repeated = json.dumps(proposal('clarification_required'))
        self.provider.generate.side_effect = [repeated, repeated, json.dumps(proposal())]
        first = self.call(refinement_enabled=True)
        result = self.call(refinement_enabled=True, refinement_session_id=first['refinement_session_id'],
                           clarification_answer='Pessoas distintas, todas as localidades e todo o período.')
        self.assertEqual(result['status'], 'ready_for_confirmation')
        self.assertNotIn('previous_questions', self.provider.generate.call_args.args[0])
        self.assertEqual(len(result['confirmed_clarifications']), 1)
        self.execute.assert_not_called()

    def test_persistent_repetition_fails_without_committing_or_executing(self):
        self.provider.generate.return_value = json.dumps(proposal('clarification_required'))
        first = self.call(refinement_enabled=True)
        with self.assertRaises(HTTPException) as err:
            self.call(refinement_enabled=True, refinement_session_id=first['refinement_session_id'],
                      clarification_answer='Pessoas distintas, todo o período disponível.')
        self.assertEqual(err.exception.status_code, 502)
        self.assertEqual(self.provider.generate.call_count, 3)
        self.assertEqual(refinement._sessions[first['refinement_session_id']].rounds, 1)
        self.execute.assert_not_called()

    def test_bad_json_or_timeout_never_executes_and_can_retry(self):
        for failure in ['not json', TimeoutError()]:
            self.provider.generate.side_effect = failure if isinstance(failure, Exception) else None
            self.provider.generate.return_value = failure
            with self.assertRaises(HTTPException) as err:
                self.call(refinement_enabled=True)
            self.assertEqual(err.exception.status_code, 502)
            sid = err.exception.detail['refinement_session_id']
            self.provider.generate.side_effect = None
            self.provider.generate.return_value = json.dumps(proposal())
            self.call(refinement_enabled=True, refinement_session_id=sid)
        self.execute.assert_not_called()

    def test_inconsistent_ready_is_rejected(self):
        result = proposal()
        result['quality']['unambiguity']['status'] = 'partial'
        self.provider.generate.return_value = json.dumps(result)
        with self.assertRaises(HTTPException):
            self.call(refinement_enabled=True)
        self.execute.assert_not_called()

    def test_format_errors_are_repaired_once(self):
        invalids = []
        too_many = proposal('clarification_required')
        too_many['questions'] = ['Qual detalhe?'] * 7
        invalids.append(too_many)
        missing = proposal()
        del missing['quality']['data_availability']
        invalids.append(missing)
        inconsistent = proposal()
        inconsistent['quality']['unambiguity']['status'] = 'partial'
        invalids.append(inconsistent)
        for invalid in invalids:
            self.provider.generate.side_effect = [json.dumps(invalid), json.dumps(proposal())]
            result = self.call(refinement_enabled=True)
            self.assertEqual(result['status'], 'ready_for_confirmation')
            self.assertIn('CORREÇÃO OBRIGATÓRIA', self.provider.generate.call_args.args[0])
        self.execute.assert_not_called()

    def test_many_distinct_questions_remain_pending(self):
        pending = proposal('clarification_required')
        pending['questions'] = [f'Detalhe {index}?' for index in range(7)]
        self.provider.generate.return_value = json.dumps(pending)
        result = self.call(refinement_enabled=True)
        self.assertEqual(len(result['clarification_questions']), 3)
        self.assertEqual('\n'.join(result['clarification_questions']).splitlines(), pending['questions'])
        self.execute.assert_not_called()

    def test_known_omission_is_rewritten_without_asking_user_again(self):
        self.review.side_effect = [
            {'preserved': False, 'action': 'repair', 'reason': 'Escopo omitido', 'questions': [],
             'issues': [{'kind': 'missing_in_proposal', 'requirement': 'Escopo', 'evidence': 'Todo o período'}]},
            {'preserved': True, 'action': 'accept', 'reason': 'Preservado', 'questions': [], 'issues': []}]
        result = self.call(refinement_enabled=True)
        self.assertEqual(result['status'], 'ready_for_confirmation')
        self.assertEqual(len(result['preservation_review_history']), 2)
        self.assertEqual(result['clarification_questions'], [])
        self.assertEqual(self.provider.generate.call_count, 2)
        self.execute.assert_not_called()

    def test_failed_internal_repair_does_not_approve(self):
        self.review.return_value = {'preserved': False, 'action': 'repair', 'reason': 'Escopo omitido',
                                    'questions': [], 'issues': []}
        with self.assertRaises(HTTPException):
            self.call(refinement_enabled=True)
        self.assertEqual(self.provider.generate.call_count, 2)
        self.execute.assert_not_called()

    def test_semantic_review_blocks_proposal_without_authorized_dates(self):
        self.review.return_value = {'preserved': False, 'reason': 'Período acrescentado sem autorização.',
                                    'questions': ['Qual período deseja considerar?']}
        result = self.call(refinement_enabled=True)
        self.assertEqual(result['status'], 'clarification_required')
        self.assertEqual(result['quality_assessment']['unambiguity']['status'], 'partial')
        with self.assertRaises(HTTPException):
            self.call(refinement_enabled=True, refinement_session_id=result['refinement_session_id'],
                      confirm_refined_question=True)
        self.execute.assert_not_called()

    def test_unsupported_does_not_execute(self):
        self.provider.generate.return_value = json.dumps(proposal('unsupported'))
        result = self.call(refinement_enabled=True)
        self.assertEqual(result['status'], 'unsupported')
        self.execute.assert_not_called()

    def test_missing_person_key_overrides_model_approval(self):
        self.person_check.return_value = 'Chave de pessoa não documentada.'
        result = self.call(refinement_enabled=True)
        self.assertEqual(result['status'], 'unsupported')
        self.assertEqual(result['quality_assessment']['implementation_support']['status'], 'not_assessable')
        with self.assertRaises(HTTPException):
            self.call(refinement_enabled=True, refinement_session_id=result['refinement_session_id'],
                      confirm_refined_question=True)
        self.execute.assert_not_called()

    def test_expired_session_and_disabled_continuation_rejected(self):
        for enabled in [True, False]:
            with self.assertRaises(HTTPException):
                self.call(refinement_enabled=enabled, refinement_session_id='missing')
        self.execute.assert_not_called()

    def test_changed_model_is_rejected(self):
        result = self.call(refinement_enabled=True)
        with self.assertRaises(HTTPException):
            ask(AskRequest(question=result['original_question'], model='other',
                           refinement_enabled=True, refinement_session_id=result['refinement_session_id']))
        self.execute.assert_not_called()

    def test_correction_of_candidate_requires_new_confirmation(self):
        first = self.call(refinement_enabled=True)
        sid = first['refinement_session_id']
        self.provider.generate.return_value = json.dumps(proposal('clarification_required'))
        result = self.call(refinement_enabled=True, refinement_session_id=sid,
                           clarification_answer='Na verdade quero doses.')
        self.assertEqual(result['status'], 'clarification_required')
        self.execute.assert_not_called()


    def test_clarification_in_wrong_field_is_not_executed(self):
        result = proposal('clarification_required')
        result.update(question='Qual período?', questions=[])
        result['quality']['analytical_specificity']['status'] = 'clarification_required'
        self.provider.generate.return_value = json.dumps(result)
        response = self.call(refinement_enabled=True)
        self.assertEqual(response['clarification_questions'], ['Qual período?'])
        self.assertEqual(response['quality_assessment']['analytical_specificity']['status'], 'partial')
        self.execute.assert_not_called()


class PreservationReviewTests(unittest.TestCase):
    def test_field_lookup_preserves_dataset_and_casing(self):
        metadata = {'datasets': {'cadastro': {'fields': {'TIPO_GESTAO': 'Gestão'}},
                                 'outra': {'fields': {'SUBTIPO_GESTAO': 'Subtipo'}}}}
        self.assertEqual(refinement.cited_fields(metadata, 'Agrupe por tipo_gestao.'),
                         {'cadastro': {'TIPO_GESTAO': 'Gestão'}})

    def test_consolidation_receives_user_evidence_without_metadata_or_reference(self):
        current = {'original_question': 'Quantas UBS ativas?',
                   'user_clarifications_in_order': ['Conte CNES distintos no cadastro, sem inferir atividade.'],
                   'questions_answered_by_latest_reply': ['Qual cadastro?']}
        with patch('services.question_refinement.get_llm') as llm:
            llm.return_value.generate.return_value = json.dumps({
                'question': 'Quantos CNES distintos há no cadastro, sem inferir atividade?'})
            result = refinement.consolidate_request('test', current)
            prompt = llm.return_value.generate.call_args.args[0]
        payload = json.loads(prompt.split('ENTRADA:\n')[1])
        self.assertEqual(payload['user_clarifications_in_order'], current['user_clarifications_in_order'])
        self.assertEqual(set(payload), {'original_question', 'user_clarifications_in_order', 'previous_assistant_questions'})
        self.assertIn('sem inferir atividade', result)

    def review(self, responses, source='Conte registros, não pessoas.', question='Quantos registros?'):
        with patch('services.question_refinement.get_llm') as llm:
            llm.return_value.generate.side_effect = [json.dumps(r) for r in responses]
            result = refinement.review_proposal('test', {'current_request': {
                'original_question': source, 'user_clarifications_in_order': []}}, question)
            return result, llm.return_value.generate.call_args_list

    def test_known_omission_with_five_questions_is_repair_not_error(self):
        result, calls = self.review([{'action': 'repair', 'reason': 'Unidade omitida',
            'questions': ['Pessoas ou registros?'] * 5, 'issues': [{
                'kind': 'missing_in_proposal', 'requirement': 'Contar registros',
                'evidence': 'Conte registros, não pessoas.'}]}])
        self.assertEqual(result['action'], 'repair')
        self.assertFalse(result['preserved'])
        self.assertEqual(result['questions'], [])
        self.assertEqual(len(calls), 1)

    def test_question_without_issue_remains_unresolved_not_approved(self):
        result, _ = self.review([{'action': 'ask_user', 'reason': 'Medida ausente',
            'questions': ['Qual medida deseja?'], 'issues': []}])
        self.assertFalse(result['preserved'])
        self.assertEqual(result['issues'][0]['kind'], 'unresolved_input')

    def test_grouped_questions_do_not_discard_unresolved_choices(self):
        questions = ['Qual detalhe ' + str(n) + '?' for n in range(5)]
        result, _ = self.review([{'action': 'ask_user', 'reason': 'Faltam escolhas',
                                  'questions': questions, 'issues': []}])
        self.assertLessEqual(len(result['questions']), 3)
        self.assertEqual(len(result['issues']), 5)
        for question in questions:
            self.assertIn(question, '\n'.join(result['questions']))

    def test_escaped_evidence_recovers_exact_user_excerpt(self):
        result, _ = self.review([{'action': 'repair', 'reason': 'Escopo omitido',
            'questions': [], 'issues': [{'kind': 'missing_in_proposal', 'requirement': 'Escopo',
                'evidence': 'Escopo:\\n- Todo o período.'}]}], source='Escopo:\n- Todo o período.')
        self.assertEqual(result['issues'][0]['evidence'], 'Escopo:\n- Todo o período.')

    def test_invented_evidence_is_not_accepted(self):
        invalid = {'action': 'repair', 'reason': 'Escopo omitido', 'questions': [],
                   'issues': [{'kind': 'missing_in_proposal', 'requirement': 'Somente RJ',
                               'evidence': 'Somente RJ'}]}
        with self.assertRaises(ValueError):
            self.review([invalid, invalid])

    def test_restore_original_terminal_punctuation(self):
        result, _ = self.review([{'action': 'repair', 'reason': 'Escopo', 'questions': [],
            'issues': [{'kind': 'missing_in_proposal', 'requirement': 'Dose',
                        'evidence': "Qual UF tem mais registros de '1ª Dose'."}]}],
            source="Qual UF tem mais registros de '1ª Dose'?")
        self.assertEqual(result['issues'][0]['evidence'], "Qual UF tem mais registros de '1ª Dose'?")

    def test_review_retry_uses_review_schema_instructions(self):
        invalid = {'action': 'repair', 'reason': 'Rejeitado', 'questions': [], 'issues': []}
        valid = {'action': 'accept', 'reason': 'Preservado', 'questions': [], 'issues': []}
        result, calls = self.review([invalid, valid])
        correction = calls[1].args[0].split('CORREÇÃO OBRIGATÓRIA:\n')[1]
        self.assertNotIn('clarification_required', correction)
        self.assertTrue(result['preserved'])


if __name__ == '__main__':
    unittest.main()
