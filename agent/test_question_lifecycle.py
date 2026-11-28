"""Run from project root: python -m unittest agent.test_question_lifecycle"""
import unittest
from agent.question_lifecycle import is_answered, reconcile_needs, record_question, reconcile_history
from agent.beam_planner import rank_questions

class QuestionLifecycleTests(unittest.TestCase):
    def test_canonical_preference(self):
        req = {'sleep_position': 'side', 'preferences': [{'attribute':'cooling','value':'high'}]}
        self.assertTrue(is_answered(req, 'cooling'))
        self.assertFalse(is_answered(req, 'firmness'))
        self.assertNotIn('cooling', [r['slot'] for r in rank_questions(req)])

    def test_question_asked_not_repeated(self):
        req = {}
        needs = reconcile_needs({}, req, ['firmness'])
        needs, history = record_question(needs, [], question='How firm?', targets=['firmness'], turn=1)
        self.assertEqual(needs['firmness']['status'], 'ASKED')
        self.assertNotIn('firmness', [r['slot'] for r in rank_questions(req, information_needs=needs)])
        self.assertEqual(len(history), 1)

    def test_unsolicited_multiple_answers(self):
        req = {'sleep_position':'side', 'preferences':[{'attribute':'cooling','value':'yes'}, {'attribute':'firmness','value':'medium'}]}
        needs = reconcile_needs({}, req, ['sleep_position','cooling','firmness'])
        self.assertTrue(all(v['status']=='ANSWERED' for v in needs.values()))

    def test_multi_target_and_correction(self):
        needs, history = record_question({}, [], question='Share and motion?', targets=['partner','motion_isolation'], turn=1)
        req = {'partner': True}
        needs = reconcile_needs(needs, req, ['partner','motion_isolation'])
        self.assertEqual(needs['partner']['status'], 'ANSWERED')
        self.assertEqual(needs['motion_isolation']['status'], 'ASKED')
        self.assertEqual(reconcile_history(history, req)[0]['status'], 'ASKED')
        req['preferences'] = [{'attribute':'motion_isolation','value':'high'}]
        self.assertEqual(reconcile_history(history, req)[0]['status'], 'ANSWERED')

    def test_declined_excluded(self):
        ranked = rank_questions({}, information_needs={'sleep_position': {'status':'DECLINED'}})
        self.assertNotIn('sleep_position', [r['slot'] for r in ranked])

if __name__ == '__main__': unittest.main()
