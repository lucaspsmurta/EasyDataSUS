import unittest
from unittest.mock import Mock, patch
from backend.evaluation.refinement import dialogue, resume_run, replace_checkpoint, conversational_reply
from backend.services.refinement_state import scripted_answer


class DialogueRunnerTests(unittest.TestCase):
    def test_place_identity_does_not_supply_location_or_time(self):
        facts = {'geografia': 'Residência.', 'municipio': 'Código local.', 'periodo': 'Ano passado.'}
        self.assertEqual(conversational_reply(facts, ['Como identificar os municípios?']),
                         {'municipio': 'Código local.'})

    natural = {'id': 1, 'original_question': 'Quantas doses?',
               'facts': {'periodo': 'Todo o ano.', 'local': 'Somente Recife.'}}

    def test_only_requested_answers_reach_model_and_confirmation(self):
        call = Mock(side_effect=[
            {'status': 'clarification_required', 'refinement_session_id': 's',
             'clarification_questions': ['Qual período?']},
            {'status': 'ready_for_confirmation', 'refinement_session_id': 's',
             'refined_question': 'Quantas doses no ano?'},
            {'success': True}])
        review = Mock(return_value={'preserved': True})
        result = dialogue(self.natural, 'test', call, confirm_check=review)
        self.assertEqual(result['status'], 'executed')
        self.assertEqual(review.call_args.args[0]['answers'], ['Todo o ano.'])
        self.assertNotIn('Recife', str(call.call_args_list) + str(review.call_args_list))

    def test_conversation_never_restates_on_review_failure(self):
        ready = {'status': 'ready_for_confirmation', 'refinement_session_id': 's',
                 'refined_question': 'Quantas doses?'}
        for reviewer in [Mock(side_effect=ValueError('Evidence must be a literal excerpt')),
                         Mock(return_value={'preserved': False, 'action': 'repair'})]:
            call = Mock(return_value=ready)
            result = dialogue(self.natural, 'test', call, confirm_check=reviewer)
            self.assertIn(result['status'], ['confirmation_rejected', 'confirmation_review_error'])
            self.assertEqual(call.call_count, 1)
        call = Mock(return_value={'status': 'unsupported', 'refinement_session_id': 's'})
        self.assertEqual(dialogue(self.natural, 'test', call)['status'], 'unsupported')
        self.assertEqual(call.call_count, 1)
    @patch('backend.evaluation.refinement.time.sleep')
    def test_transient_checkpoint_lock(self, sleep):
        temporary = Mock()
        temporary.replace.side_effect = [PermissionError(), None]
        replace_checkpoint(temporary, 'partial')
        self.assertEqual(temporary.replace.call_count, 2)
        sleep.assert_called_once()

    def test_resume_archives_pending_dialogue_and_keeps_completed(self):
        planned = dict(protocol='v9', model='test', strategy='llm_first', reference_sha256='a',
                       cases_sha256='b', max_turns=4, started_at='now')
        saved = dict(planned, results=[{'id': 3, 'assessment': {'status': 'incorrect'}}],
                     in_progress={'id': 8})
        cases = [{'id': 3}, {'id': 8}]
        with self.assertRaises(ValueError):
            resume_run(saved, dict(planned, protocol='v8'), cases)
        restored = resume_run(saved, planned, cases)
        self.assertEqual(restored['interruptions'][0]['discarded_dialogue']['id'], 8)
        self.assertEqual(restored['results'][0]['assessment']['status'], 'incorrect')

    case = {'id': 1, 'original_question': 'Quantas doses?',
            'clarification_answer': 'Todos os registros do conjunto carregado.'}

    def test_scripted_reply_contains_choices_not_assistant_questions(self):
        answer = scripted_answer(self.case['clarification_answer'],
                                 ['Qual período?', 'Qual local?'])
        self.assertEqual(answer, self.case['clarification_answer'])

    def test_confirmation_review_rejects_changed_intent(self):
        call = Mock(return_value={'status': 'ready_for_confirmation', 'refinement_session_id': 's',
                                  'refined_question': 'Quantas doses em 2026?', 'clarification_questions': []})
        review = Mock(return_value={'preserved': False, 'reason': 'Data não solicitada', 'questions': []})
        result = dialogue(self.case, 'test', call, confirm_check=review)
        self.assertEqual(result['status'], 'confirmation_rejected')
        self.assertEqual(call.call_count, 1)

    def test_omitted_script_requirement_is_supplied_before_confirmation(self):
        ready = {'status': 'ready_for_confirmation', 'refinement_session_id': 's',
                 'refined_question': 'Quantas doses?', 'clarification_questions': []}
        call = Mock(side_effect=[ready, ready, {'success': True}])
        review = Mock(side_effect=[{'preserved': False, 'action': 'repair', 'issues': [
            {'kind': 'missing_in_proposal', 'evidence': self.case['clarification_answer']}]},
            {'preserved': True}])
        result = dialogue(self.case, 'test', call, confirm_check=review)
        self.assertEqual(result['status'], 'executed')
        self.assertIn('clarification_answer', call.call_args_list[1].args[0])
        self.assertTrue(call.call_args_list[2].args[0]['confirm_refined_question'])

    def test_script_cannot_invent_missing_information(self):
        call = Mock(return_value={'status': 'clarification_required', 'refinement_session_id': 's',
                                  'clarification_questions': ['Qual orçamento disponível?']})
        result = dialogue(self.case, 'test', call)
        self.assertEqual(result['status'], 'scripted_answer_unavailable')
        self.assertEqual(call.call_count, 1)

    def test_invalid_evidence_requires_a_new_review_before_execution(self):
        ready = {'status': 'ready_for_confirmation', 'refinement_session_id': 's',
                 'refined_question': 'Quantas doses?', 'clarification_questions': []}
        call = Mock(return_value=ready)
        review = Mock(side_effect=ValueError('Evidence must be a literal excerpt'))
        result = dialogue(self.case, 'test', call, confirm_check=review)
        self.assertEqual(result['status'], 'confirmation_review_error')
        self.assertEqual(call.call_count, 2)
        self.assertEqual(call.call_args.args[0]['clarification_answer'], self.case['clarification_answer'])
        self.assertNotIn('confirm_refined_question', call.call_args.args[0])

    def test_unsupported_remains_blocked_after_restatement(self):
        call = Mock(return_value={'status': 'unsupported', 'refinement_session_id': 's'})
        self.assertEqual(dialogue(self.case, 'test', call)['status'], 'unsupported')
        self.assertEqual(call.call_count, 2)

    def test_state_scope_preserves_zero_counts(self):
        rule = 'Inclua todas as UFs presentes, mesmo quando as contagens forem zero.'
        self.assertEqual(scripted_answer(rule, ['Todos os estados?']), rule)

    def test_clarification_confirmation_and_execution(self):
        call = Mock(side_effect=[
            {'status': 'clarification_required', 'refinement_session_id': 's',
             'clarification_questions': ['Qual período?']},
            {'status': 'ready_for_confirmation', 'refinement_session_id': 's',
             'refined_question': 'Quantas doses no conjunto?', 'clarification_questions': []},
            {'success': True, 'sql': 'SELECT count() FROM vacinacao', 'data': [[1]]}])
        result = dialogue(self.case, 'test', call)
        self.assertEqual(result['status'], 'executed')
        requests = [a.args[0] for a in call.call_args_list]
        self.assertIn(self.case['clarification_answer'], requests[1]['clarification_answer'])
        self.assertTrue(requests[2]['confirm_refined_question'])
        self.assertTrue(all(r['question'] == self.case['original_question'] for r in requests))
        self.assertNotIn('reference_sql', str(requests))

    def test_no_progress_stops_without_confirmation(self):
        call = Mock(return_value={'status': 'clarification_required', 'refinement_session_id': 's',
                                  'clarification_questions': ['Qual período?']})
        result = dialogue(self.case, 'test', call)
        self.assertEqual(result['status'], 'no_progress')
        self.assertEqual(call.call_count, 2)

    def test_unsupported_and_errors_stop(self):
        for call, status in [(Mock(return_value={'status': 'unsupported'}), 'unsupported'),
                             (Mock(side_effect=RuntimeError('timeout')), 'request_error')]:
            self.assertEqual(dialogue(self.case, 'test', call)['status'], status)
            self.assertEqual(call.call_count, 1)

    def test_limit_allows_final_confirmation_but_not_extra_refinement(self):
        ready = {'status': 'ready_for_confirmation', 'refinement_session_id': 's',
                 'refined_question': 'Quantas doses?', 'clarification_questions': []}
        call = Mock(side_effect=[ready, {'success': False}])
        self.assertEqual(dialogue(self.case, 'test', call, 1)['status'], 'execution_failed')
        call = Mock(return_value={'status': 'clarification_required', 'refinement_session_id': 's',
                                  'clarification_questions': ['Qual período?']})
        self.assertEqual(dialogue(self.case, 'test', call, 1)['status'], 'turn_limit')
        self.assertEqual(call.call_count, 1)

    def test_checkpoint_keeps_turns_on_interruption(self):
        saved = []
        with self.assertRaises(KeyboardInterrupt):
            dialogue(self.case, 'test', Mock(side_effect=KeyboardInterrupt),
                     checkpoint=lambda r: saved.append(r))
        self.assertEqual(len(saved[-1]['turns']), 1)

    def test_error_retains_underlying_cause_and_model_output(self):
        exc = RuntimeError('Falha ao refinar')
        exc.__cause__ = ValueError('Inconsistent ready status')
        exc.generation_diagnostics = [{'stage': 'llm_response', 'response': '{"status":"ready_for_confirmation"}'}]
        result = dialogue(self.case, 'test', Mock(side_effect=exc))
        error = result['turns'][0]
        self.assertEqual(error['causes'][0]['message'], 'Inconsistent ready status')
        self.assertEqual(error['generation_diagnostics'], exc.generation_diagnostics)
        self.assertEqual(result['status'], 'request_error')
