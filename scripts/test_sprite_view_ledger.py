"""Directional H3 operations share a task budget and one retry history per target."""
from pathlib import Path
import hashlib
import json
import tempfile
import unittest

from PIL import Image, ImageDraw

import sprite_task_ledger as ledger
import test_sprite_task_ledger as history_fixtures
from sheet_workflow_state import encoded, sha_file


ORIGINAL = 'a' * 64
START = 'b' * 64
END = 'c' * 64
POLICY = 'directional_action_v1'


def view_request(action='walk_turn', start='left', end='front'):
    turn = action == 'walk_turn'
    guides = dict(original_sha256=ORIGINAL, start=dict(orientation=start, sha256=START))
    if turn:
        guides['end'] = dict(orientation=end, sha256=END)
    request = dict(route='video', action=action, orientation=end if turn else start, view_guides=guides)
    if turn:
        request['start_orientation'] = start
    return request


def descriptor(request):
    return ledger.view_generation_descriptor(request, ORIGINAL)


class ViewLedgerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.auth = dict(task_id='reviewed-character', cap_usd='1', budget_basis='fal_operational_reservations',
                         allowed_operations=['provider_animation', 'alpha_edge_cleanup'], evidence_ref='user:1')

    def task(self, request, **requirements):
        target = dict(target_id='sprite', source_sha256=ORIGINAL, action=request['action'],
                      orientation=request['orientation'], requirements=requirements)
        return ledger.create_task(self.root, self.auth, [target])['task_manifest']

    def bind(self, task, run):
        ledger.bind_run(task, dict(run_id=run, target_id='sprite', scope_sha256=ORIGINAL,
                                   manifest_path=str(self.root / run / 'run-manifest.json')))

    def begin(self, task, req, run='one', *, correction=None, limit=2, policy=POLICY):
        self.bind(task, run)
        return ledger.begin_attempt(task, run, run + ':attempt-01', descriptor(req), limit, correction,
                                    raw_review_policy=policy)

    def assert_block(self, reason, fn, *args, **kwargs):
        with self.assertRaises(ledger.WorkflowError) as raised:
            fn(*args, **kwargs)
        self.assertEqual(reason, raised.exception.code)

    def test_all_eight_turns_and_six_fixed_depth_views_accept_only_their_target(self):
        self.assertTrue(callable(getattr(ledger, 'view_generation_descriptor', None)),
                        'the ledger must bind directional H3 inputs to the authorized target')
        for side in ('left', 'right'):
            for depth in ('front', 'back'):
                for start, end in ((side, depth), (depth, side)):
                    with self.subTest(start=start, end=end):
                        req = view_request(start=start, end=end)
                        task = self.task(req, start_orientation=start)
                        strategy = self.begin(task, req)
                        self.assertEqual(1, ledger.inspect_task(task)['strategies'][strategy]['attempts_used'])
                        for wrong_requirements in ({}, {'start_orientation': end}):
                            self.assert_block('TASK_SCOPE_MISMATCH', self.begin, self.task(req, **wrong_requirements), req)
        for action in ('walk', 'attack'):
            for orientation in ('front', 'back', 'front_left', 'front_right', 'back_left', 'back_right'):
                req = view_request(action, start=orientation)
                self.begin(self.task(req), req)

    def test_role_swaps_duplicate_guide_bytes_wrong_original_and_incompatible_scope_fail_closed(self):
        self.assertTrue(callable(getattr(ledger, 'view_generation_descriptor', None)))
        for req in (view_request(start='front', end='back'), view_request(start='left', end='right'),
                    view_request(start='left', end='front_left'), view_request('run', start='front')):
            self.assert_block('TASK_POLICY_UNSUPPORTED', descriptor, req)
        for part, key, value in (('end', 'sha256', START), ('start', 'orientation', 'front'), ('end', 'orientation', 'left')):
            req = view_request()
            req['view_guides'][part][key] = value
            self.assert_block('TASK_SOURCE_MISMATCH', descriptor, req)
        req = view_request()
        req['view_guides']['original_sha256'] = END
        self.assert_block('TASK_SOURCE_MISMATCH', descriptor, req)
        req = view_request()
        del req['view_guides']['end']
        self.assert_block('TASK_SOURCE_MISMATCH', descriptor, req)
        req = view_request('walk', start='front')
        req['view_guides']['end'] = dict(orientation='back', sha256=END)
        self.assert_block('TASK_SOURCE_MISMATCH', descriptor, req)
        task = self.task(view_request(), start_orientation='left')
        for policy in (None, 'lateral_action_v1'):
            self.assert_block('RAW_REVIEW_POLICY_REQUIRED', self.begin, task, view_request(), policy=policy)

    def test_new_guides_prompt_and_price_cannot_reopen_a_pending_or_exhausted_h3(self):
        self.assertTrue(callable(getattr(ledger, 'view_generation_descriptor', None)))
        req = view_request()
        task = self.task(req, start_orientation='left')
        strategy = self.begin(task, req)
        primary = 'one:attempt-01:primary'
        cleanup = 'one:attempt-01:cleanup'
        plan = dict(schema='sprite_deferred_cleanup_v1', primary_operation_id=primary, primary_config_sha256=START,
                    model='fal-ai/ideogram/remove-background', input={'sync_mode': False}, reserved_units=1,
                    source_from='video_sample_grid_v1', source_limits=dict(mime='image/png', max_bytes=10485760,
                                                                         max_width=4096, max_height=4096))
        ledger.reserve_plan(task, 'one', 'one:attempt-01', strategy, [
            dict(operation_id=primary, kind='provider_animation', config_sha256=START, quote_sha256=END, amount_usd='.3'),
            dict(operation_id=cleanup, kind='alpha_edge_cleanup', deferred_config=plan, quote_sha256=END, amount_usd='.1')])
        self.assertTrue(ledger.mark_submission(task, primary)['submit_allowed'])
        changed = view_request()
        changed.update(prompt='a new travel sentence', max_cost_usd=.8, seed=7)
        changed['view_guides']['end']['sha256'] = 'd' * 64
        self.assert_block('TASK_SUBMISSION_UNRESOLVED', self.begin, task, changed, 'two')
        ledger.record_outcome(task, primary, dict(status='pending', evidence='queue:1', provider_request_id='known-1'))
        correction = dict(defect='raw_motion:orientation', plan='Establish the front contact before recovery', evidence='review:1')
        ledger.record_review(task, 'one', 'one:attempt-01', 'reject', [correction['defect']], correction['evidence'])
        self.assert_block('RAW_STRATEGY_REQUIRES_REVIEW', self.begin, task, changed, 'two', correction=correction)
        self.assertEqual({'submit_allowed': False, 'provider_request_id': 'known-1'}, ledger.mark_submission(task, primary))
        ledger.record_outcome(task, primary, dict(status='completed', evidence='raw:1', provider_request_id='known-1'))
        self.assert_block('RAW_STRATEGY_REQUIRES_REVIEW', self.begin, task, changed, 'two', correction=correction)
        ledger.release_unsubmitted(task, cleanup, 'review:1')
        self.assert_block('TASK_STRATEGY_COLLISION', self.begin, task, changed, 'two', limit=3, correction=correction)
        self.assertEqual(strategy, self.begin(task, changed, 'two', correction=correction))
        changed['view_guides']['start']['sha256'] = 'e' * 64
        self.assert_block('TASK_STRATEGY_EXHAUSTED', self.begin, task, changed, 'three', correction=correction)
        self.assertEqual('0.3', ledger.inspect_task(task)['reserved_total_usd'])

    def closed_front_attack(self):
        source = self.root / 'original-front.png'
        sprite = Image.new('RGBA',(24,32))
        draw = ImageDraw.Draw(sprite)
        draw.rectangle((8,3,15,10),fill='tan')
        draw.rectangle((7,11,16,22),fill='steelblue')
        for x in (4,17):
            draw.rectangle((x,12,x+2,20),fill='tan')
        for x in (7,13):
            draw.rectangle((x,23,x+3,29),fill='slategray')
        sprite.save(source)
        original = sha_file(source)
        legacy = dict(route='video', model='minimax/h3-max/image-to-video', conditioning='single_source',
                      inputs=[dict(role='source',sha256=original)])
        fixture = history_fixtures.LedgerTests()
        fixture.root = self.root
        bundle = fixture.history_bundle()
        record = fixture.history_record(descriptor=legacy)
        record.update(target_id='sprite',source_sha256=original)
        bundle['attempts'] = [record]
        bundle['coverage']['target_ids'] = ['sprite']
        bundle['reservations'][0].update(target_id='sprite',source_sha256=original)
        requirement = dict(schema='sprite_history_requirement_v1',migration_id=bundle['migration_id'],
                           bundle_sha256=hashlib.sha256(encoded(bundle)).hexdigest())
        target = dict(target_id='sprite', source_sha256=original, action='attack', orientation='front',requirements={})
        task = ledger.create_task(self.root,self.auth,[target],historical_import=requirement)['task_manifest']
        ledger.import_task_history(task,bundle)
        self.bind(task,'one')
        return task,source,original

    def test_closed_single_source_h3_cannot_rebuy_the_original_as_a_reviewed_frontal_guide(self):
        task,source,original = self.closed_front_attack()
        req = view_request('attack',start='front')
        req['view_guides']['original_sha256'] = original
        req['view_guides']['start']['sha256'] = sha_file(source)
        selected = ledger.view_generation_descriptor(req,original)
        before = ledger.inspect_task(task)
        self.assert_block('TASK_HISTORY_MECHANISM_CLOSED',ledger.check_history_context,task,'sprite',selected)
        self.assert_block('TASK_HISTORY_MECHANISM_CLOSED',ledger.begin_attempt,task,'one','one:attempt-01',selected,
                          raw_review_policy=POLICY)
        self.assertEqual(before,ledger.inspect_task(task))

    def test_reencoding_the_same_visible_frontal_pose_does_not_reopen_closed_history(self):
        task,source,original = self.closed_front_attack()
        recompressed = self.root / 'recompressed.png'
        with Image.open(source) as sprite:
            sprite.save(recompressed,compress_level=0)
        self.assertNotEqual(sha_file(source),sha_file(recompressed))
        with Image.open(source) as a, Image.open(recompressed) as b:
            same_pixels = a.convert('RGBA').tobytes() == b.convert('RGBA').tobytes()
        self.assertTrue(same_pixels)
        req = view_request('attack',start='front')
        req['view_guides']['original_sha256'] = original
        req['view_guides']['start'].update(sha256=sha_file(recompressed),equals_original_pixels=same_pixels)
        selected = ledger.view_generation_descriptor(req,original)
        self.assert_block('TASK_HISTORY_MECHANISM_CLOSED',ledger.check_history_context,task,'sprite',selected)

    def test_existing_directional_attempt_cannot_rebind_to_a_changed_guide_on_the_same_run(self):
        req = view_request('attack',start='front')
        task = self.task(req)
        self.begin(task,req)
        req['view_guides']['start']['sha256'] = END
        self.assert_block('TASK_STRATEGY_COLLISION',self.begin,task,req)

    def test_new_frontal_pose_after_historical_single_source_spends_under_same_task_cap(self):
        task,source,original = self.closed_front_attack()
        with Image.open(source) as sprite:
            draw = ImageDraw.Draw(sprite)
            draw.rectangle((17,12,19,20),fill=(0,0,0,0))
            draw.line([(16,12),(19,14),(21,9)],fill='tan',width=3)
            guide = self.root / 'new-front.png'
            sprite.save(guide)
        req = view_request('attack',start='front')
        req['view_guides']['original_sha256'] = original
        req['view_guides']['start'].update(sha256=sha_file(guide),equals_original_pixels=False)
        selected = ledger.view_generation_descriptor(req,original)
        self.assertIsNone(ledger.check_history_context(task,'sprite',selected))
        attempt_id = 'one:attempt-01'
        strategy = ledger.begin_attempt(task,'one',attempt_id,selected,raw_review_policy=POLICY)
        primary = dict(operation_id=attempt_id+':primary',kind='provider_animation',config_sha256=START,quote_sha256=END,amount_usd='.61')
        self.assert_block('TASK_BUDGET_EXCEEDED',ledger.reserve_plan,task,'one',attempt_id,strategy,[primary])
        primary['amount_usd'] = '.3'
        ledger.reserve_plan(task,'one',attempt_id,strategy,[primary])
        # The submit marker applies the same rule with the attempt's durable input identity.
        state = ledger.inspect_task(task)
        primary_state = state['operations'][primary['operation_id']]
        state['attempts'][primary_state['attempt_key']]['guide_inputs']['start'] = original
        self.assert_block('TASK_HISTORY_MECHANISM_CLOSED',ledger._apply,state,'mark_submission',dict(operation_id=primary['operation_id']))
        self.assertFalse(primary_state['submission_started'])
        self.assertTrue(ledger.mark_submission(task,primary['operation_id'])['submit_allowed'])
        self.assertEqual('0.7',ledger.inspect_task(task)['reserved_total_usd'])

    def test_pre_identity_directional_journal_remains_inspectable_and_can_recover_known_id(self):
        for known in (False,True):
            task,source,original = self.closed_front_attack()
            req = view_request('attack',start='front')
            req['view_guides']['original_sha256'] = original
            attempt_id, primary = 'one:attempt-01', 'one:attempt-01:primary'
            strategy = ledger.begin_attempt(task,'one',attempt_id,ledger.view_generation_descriptor(req,original),raw_review_policy=POLICY)
            ledger.reserve_plan(task,'one',attempt_id,strategy,[dict(operation_id=primary,kind='provider_animation',
                                config_sha256=START,quote_sha256=END,amount_usd='.3')])
            if known:
                ledger.mark_submission(task,primary)
                ledger.record_outcome(task,primary,dict(status='pending',provider_request_id='old-view-id',evidence='queue'))
            # Reproduce the exact event representation written before individual guide input identities were recorded.
            root = Path(task).parent
            previous = json.loads(Path(task).read_bytes())['authorization_sha256']
            for path in sorted((root/'events').glob('*.json')):
                event = json.loads(path.read_bytes())
                if event['kind'] == 'begin_attempt':
                    event['payload']['effective_descriptor'].pop('guide_inputs',None)
                event['previous_sha256'] = previous
                previous = ledger._digest({k:v for k,v in event.items() if k!='sha256'})
                path.write_bytes(encoded(dict(event,sha256=previous)))
            head = json.loads((root/'head.json').read_bytes())
            (root/'head.json').write_bytes(encoded(dict(head,event_sha256=previous)))
            restored = ledger.inspect_task(task)
            self.assertEqual('0.7',restored['reserved_total_usd'])
            if known:
                self.assertEqual({'submit_allowed':False,'provider_request_id':'old-view-id'},ledger.mark_submission(task,primary))
            else:
                self.assert_block('TASK_HISTORY_UNRESOLVED',ledger.mark_submission,task,primary)


if __name__ == '__main__':
    unittest.main()
