"""Offline sequence tests. Only the provider that supplies the fixture sheets is synthetic."""
import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

import generic_sprite_workflow as workflow
from sheet_workflow_state import WorkflowError

try:
    import sprite_sequence as sequence
except ModuleNotFoundError as error:
    if error.name != 'sprite_sequence':
        raise
    sequence = None


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, value):
    Path(path).write_text(json.dumps(value), encoding='utf-8')
    return path


def canonical(image):
    image = image.convert('RGBA')
    image.paste((0, 0, 0, 0), mask=image.getchannel('A').point(lambda a: 0 if a else 255))
    return image


def fixture_provider(phases):
    def transport(command, directory):
        if command == 'pricing':
            return {'state': 'PRICED', 'estimated_cost_usd': .01}
        if command != 'execute':
            raise AssertionError(command)
        cols = min(4, len(phases))
        im = Image.new('RGBA', (cols * 64, ((len(phases) + cols - 1) // cols) * 64))
        draw = ImageDraw.Draw(im)
        for index, phase in enumerate(phases):
            x, y = index % cols * 64, index // cols * 64
            draw.rectangle((x + 20, y + 8, x + 31, y + 43), fill=(96, 130, 65, 255))
            draw.rectangle((x + 22, y + 16, x + 28, y + 22), fill=(20 + phase * 5, 70, 160, 255))
            draw.rectangle((x + 22, y + 26, x + 24, y + 29), fill=(123, 20, 40, 84))
            kx, ky = x + 20 + (phase % 5) * 2, y + 30 + (phase // 5) * 2
            draw.rectangle((kx, ky, kx + 2, ky + 2), fill=(240, 210, 45, 255))
        path = directory / 'raw.png'
        im.save(path)
        return {'state': 'DOWNLOADED', 'raw_path': str(path), 'raw_sha256': digest(path.read_bytes()),
                'request_id': 'offline-sheet'}
    return transport


class SequenceTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(sequence, 'The offline composition entry point must be available')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'character.png'
        im = Image.new('RGBA', (40, 48))
        ImageDraw.Draw(im).rectangle((15, 6, 25, 42), fill=(120, 74, 32, 255))
        im.save(self.source)
        self.output = self.root / 'sequence'
        self.plan = self.root / 'plan.json'

    def clip(self, phases, *, ms=100, action='walk', orientation='left', width=40, approve=True, source=None):
        # Construct a real historically supported scope and approval using the existing facade.
        # The image provider is local and no cost or key is used.
        original_options = workflow._options

        def legacy(options):
            prepared, missing = original_options(options)
            prepared['request'].pop('alignment_policy')
            prepared['request'].pop('camera_view_policy', None)
            return prepared, missing

        options = dict(source=str(source or self.source), action=action, orientation=orientation,
                       frames=len(phases), frame_ms=ms, canvas=f'{width}x48', strategy='sheet',
                       workspace_root=str(self.root / 'runs'), poll_seconds=0)
        with patch.object(workflow, '_options', side_effect=legacy):
            result = workflow._generate_legacy(options, transport=fixture_provider(phases))
        self.assertEqual(result['state'], 'READY_FOR_VISUAL_REVIEW', result)
        if approve:
            report = {
                'artifact_set_sha256': result['artifact_set_sha256'], 'decision': 'pass',
                'checks': {k: {'status': 'pass', 'notes': 'Synthetic fixture for the approval gates.'}
                           for k in ('identity', 'scale', 'orientation', 'framing', 'background', 'motion', 'loop')},
                'scale_anchors': [{'name': name, 'notes': 'Synthetic fixed rectangle used for this test.'}
                                  for name in ('head', 'torso')],
                'flagged_frame_findings': [{'frame': n, 'notes': 'Fixture pixel bounds inspected in test.'}
                                           for n in result['consistency']['flagged_frames']],
            }
            result = workflow.record_visual_review(result['run_manifest'], write(self.root / 'pass.json', report))
            self.assertTrue(result['delivery_allowed'], result)
        return {'run_manifest': result['run_manifest'], 'artifact_set_sha256': result['artifact_set_sha256'],
                'pivot': [width // 2, 44]}

    def plan_for(self, clips, **options):
        return write(self.plan, {'schema': 'sprite_sequence_v1',
                                 'pivot_reference': {'landmark': 'Pelvis centerline at the support plane',
                                                     'source_point': [20, 44]}, 'clips': clips, **options})

    def reviewed(self, candidate, decision='pass'):
        report = read(self.output / 'review-template.json')
        self.assertEqual(report['sequence_sha256'], candidate['sequence_sha256'])
        report['decision'] = decision
        report['played_at_recorded_timing'] = True
        for seam in report['joins']:
            seam.update(status=decision, facing='The face and toes point to the same side at the join.',
                        contact_transition='The outgoing support transfers once to the next foot without a pause.',
                        pivot_scale='The hips remain over the same ground reference and size.',
                        equipment='The carried object remains attached through these poses.')
            for item in seam['contacts']:
                item['support'] = f"Ground contact checked at output frame {item['frame']}."
        return report

    def test_decoded_sequence_over_sixteen_keeps_source_timing_pixels_and_only_drops_exact_join(self):
        clips = [self.clip(range(8)), self.clip(range(7, 15), width=56),
                 self.clip(range(15, 23), ms=150, action='attack')]
        self.plan_for(clips)
        with patch.object(workflow, '_transport', side_effect=AssertionError('no provider allowed')):
            result = sequence.compose(self.plan, self.output)
        self.assertEqual(result['state'], 'SEQUENCE_REVIEW_REQUIRED')
        self.assertFalse(result['delivery_allowed'])
        meta = read(self.output / 'sequence.json')
        self.assertEqual(meta['canvas'], [56, 48])
        self.assertEqual(meta['pivot'], [28, 44])
        self.assertEqual([clip['offset'] for clip in meta['clips']], [[8, 0], [0, 0], [8, 0]])
        self.assertEqual([item['duplicate_removed'] for item in meta['joins']], [True, False])
        self.assertEqual([item['frames'] for item in meta['joins']], [[7, 8, 9, 10], [14, 15, 16, 17]])
        self.assertEqual([r['sha256'] for r in meta['clips'][0]['frames']],
                         [digest(Path(p).read_bytes()) for p in read(clips[0]['run_manifest'])['artifact_paths']['frames']])
        expected = [(i, j) for i in range(3) for j in range(8) if (i, j) != (1, 0)]
        self.assertEqual([(r['clip'] - 1, r['frame'] - 1) for r in meta['timeline']], expected)
        self.assertEqual(meta['duration_ms'], 2700)
        self.assertTrue((self.output / 'join-01.png').is_file())
        with Image.open(self.output / 'preview.gif') as result_gif:
            self.assertIsNone(result_gif.info.get('loop'))
            self.assertEqual(result_gif.n_frames, 23)
            for n, (i, j) in enumerate(expected):
                with Image.open(meta['clips'][i]['preview']['path']) as source_gif:
                    source_gif.seek(j)
                    target = Image.new('RGBA', (56, 48))
                    target.paste(canonical(source_gif), (0 if i == 1 else 8, 0))
                result_gif.seek(n)
                self.assertEqual(canonical(result_gif).tobytes(), target.tobytes())
                self.assertEqual(result_gif.info['duration'], 150 if i == 2 else 100)
        self.assertTrue(all(Path(c['preview']['path']).is_file() for c in meta['clips']))

    def test_cycle_entry_rotates_the_approved_frames_and_uses_the_actual_join_for_deduplication(self):
        cycle = self.clip(range(8)) | {'entry_frame': 2}
        ending = self.clip([0, 18, 19, 20], ms=150, action='attack')
        for repeats_entry, last_phase in [(False, 14), (True, 1)]:
            with self.subTest(repeats_entry=repeats_entry):
                lead = self.clip([11, 12, 13, last_phase], ms=120, action='attack')
                self.plan_for([lead, cycle, ending])
                output = self.root / ('repeat' if repeats_entry else 'distinct')
                sequence.compose(self.plan, output)
                meta = read(output / 'sequence.json')
                walk_frames = [3, 4, 5, 6, 7, 8, 1] if repeats_entry else [2, 3, 4, 5, 6, 7, 8, 1]
                expected = ([(1, f) for f in [1, 2, 3, 4]] + [(2, f) for f in walk_frames]
                            + [(3, f) for f in [2, 3, 4]])
                self.assertEqual([(f['clip'], f['frame']) for f in meta['timeline']], expected)
                self.assertEqual(meta['clips'][1]['entry_frame'], 2)
                first, second = meta['joins']
                self.assertEqual((first['incoming_frame'], first['duplicate_removed'], first['frames']),
                                 (2, repeats_entry, [3, 4, 5, 6]))
                self.assertEqual((second['incoming_frame'], second['duplicate_removed'], second['frames']),
                                 (1, True, [10, 11, 12, 13] if repeats_entry else [11, 12, 13, 14]))
                original = read(cycle['run_manifest'])['artifact_paths']['frames']
                self.assertEqual([row['path'] for row in meta['clips'][1]['frames']], original)
                with Image.open(original[1]) as incoming:
                    self.assertEqual(first['incoming_png_visible_sha256'], digest(canonical(incoming).tobytes()))
                with Image.open(output / 'preview.gif') as composed:
                    self.assertEqual(composed.n_frames, len(expected))
                    for i, (clip, frame) in enumerate(expected):
                        with Image.open(meta['clips'][clip - 1]['preview']['path']) as parent:
                            parent.seek(frame - 1)
                            composed.seek(i)
                            self.assertEqual(canonical(composed).tobytes(), canonical(parent).tobytes())
                            self.assertEqual(composed.info['duration'], parent.info['duration'])

    def test_entry_at_last_frame_keeps_per_frame_delays_and_colors_through_the_wrap(self):
        clip = self.clip(range(4)) | {'entry_frame': 4}
        pinned = sequence._pin(clip, self.root, {'source_point': [20, 44]})
        pinned['offset'] = [0, 0]
        with Image.open(pinned['preview']['path']) as source:
            frames = []
            for i in range(source.n_frames):
                source.seek(i)
                frame = canonical(source)
                frame.info.clear()
                frames.append(frame)
        # Exercise the renderer with a variable-delay GIF as well as the fixed-cadence workflow fixtures.
        gif_file = self.root / 'variable-timing.gif'
        def use_preview(loop_options):
            frames[0].save(gif_file, save_all=True, append_images=frames[1:], duration=[40, 70, 120, 190],
                           disposal=2, optimize=False, **loop_options)
            pinned['preview'] = {'path': str(gif_file), 'sha256': digest(gif_file.read_bytes())}

        use_preview({'loop': 0})
        encoded, timeline, joins = sequence._render([pinned], tuple(pinned['canvas']))
        self.assertEqual(joins, [])
        self.assertEqual([(f['frame'], f['duration_ms']) for f in timeline], [(4, 190), (1, 40), (2, 70), (3, 120)])
        with Image.open(io.BytesIO(encoded)) as result, Image.open(gif_file) as source:
            for i, number in enumerate([4, 1, 2, 3]):
                result.seek(i)
                source.seek(number - 1)
                self.assertEqual(result.info['duration'], source.info['duration'])
                self.assertEqual(canonical(result).tobytes(), canonical(source).tobytes())
        use_preview({})
        with self.assertRaisesRegex(WorkflowError, 'CLIP_ENTRY_REQUIRES_LOOP'):
            sequence._render([pinned], tuple(pinned['canvas']))

    def test_explicit_first_frame_reopens_the_unchanged_default_bundle_and_review(self):
        clips = [self.clip(range(4)), self.clip(range(4, 8), action='attack')]
        self.plan_for(clips)
        candidate = sequence.compose(self.plan, self.output)
        report = write(self.root / 'review.json', self.reviewed(candidate))
        self.assertTrue(sequence.review(self.plan, self.output, report)['delivery_allowed'])
        before = {p.name: p.read_bytes() for p in self.output.iterdir() if p.is_file()}
        self.plan_for([entry | {'entry_frame': 1} for entry in clips])
        reopened = sequence.inspect(self.plan, self.output)
        self.assertEqual(reopened['sequence_sha256'], candidate['sequence_sha256'])
        self.assertTrue(reopened['delivery_allowed'])
        sequence.compose(self.plan, self.output)
        self.assertEqual({p.name: p.read_bytes() for p in self.output.iterdir() if p.is_file()}, before)

    def test_nonfirst_entry_requires_an_approved_loop_and_a_one_based_integer_in_range(self):
        walk = self.clip(range(4))
        attack = self.clip(range(4, 8), action='attack')
        pending = self.clip(range(4, 8), approve=False)
        for clip, entry, reason in [(walk, x, 'CLIP_ENTRY_INVALID') for x in (True, False, 0, -1, 5, 2.0, '2', None)] + [
                (attack, 2, 'CLIP_ENTRY_REQUIRES_LOOP'), (pending, 2, 'CLIP_APPROVAL_REQUIRED')]:
            with self.subTest(entry=entry, reason=reason):
                self.plan_for([walk, clip | {'entry_frame': entry}])
                with self.assertRaisesRegex(WorkflowError, reason):
                    sequence.compose(self.plan, self.output)
                self.assertFalse(self.output.exists())

    def test_whole_clip_padding_moves_the_pivot_in_y_without_erasing_vertical_motion(self):
        first, second = self.clip(range(4)), self.clip(range(4, 8), width=56)
        second['pivot'][1] = 40
        self.plan_for([first, second])
        sequence.compose(self.plan, self.output)
        meta = read(self.output / 'sequence.json')
        self.assertEqual(meta['canvas'], [56, 52])
        self.assertEqual([c['offset'] for c in meta['clips']], [[8, 0], [0, 4]])
        with Image.open(self.output / 'preview.gif') as preview, Image.open(meta['clips'][1]['preview']['path']) as src:
            preview.seek(4)
            base = Image.new('RGBA', (56, 52)); base.paste(canonical(src), (0, 4))
            self.assertEqual(canonical(preview).tobytes(), base.tobytes())

    def test_centered_mixed_pivots_add_only_common_transparent_columns_and_preserve_every_frame(self):
        old = self.clip(range(4), width=1254)
        walk = self.clip(range(4, 8), width=1254) | {'entry_frame': 2}
        for old_x, expected_width, expected_pivot, left_margin in [(552, 1403, 701, 74), (702, 1404, 702, 0)]:
            with self.subTest(old_x=old_x):
                clips = [old | {'pivot': [old_x, 41]}, walk]
                self.plan_for(clips)
                original = self.root / f'base-{old_x}'
                sequence.compose(self.plan, original)
                baseline = read(original / 'sequence.json')
                self.assertEqual(baseline['canvas'], [1329, 51])
                self.plan_for(clips, center_pivot_x=True)
                output = self.root / f'centered-{old_x}'
                result = sequence.compose(self.plan, output)
                meta = read(output / 'sequence.json')
                self.assertIs(meta['center_pivot_x'], True)
                self.assertEqual(meta['canvas'], [expected_width, 51])
                self.assertEqual(meta['pivot'], [expected_pivot, 44])
                self.assertLessEqual(abs(meta['pivot'][0] - expected_width / 2), 0.5)
                self.assertLessEqual(abs(meta['pivot'][0] - (expected_width - 1) / 2), 0.5)
                self.assertEqual([c['offset'] for c in meta['clips']],
                                 [[c['offset'][0] + left_margin, c['offset'][1]] for c in baseline['clips']])
                self.assertEqual([row['frame'] for row in meta['timeline']], [1, 2, 3, 4, 2, 3, 4, 1])
                with Image.open(original / 'preview.gif') as prior, Image.open(output / 'preview.gif') as current:
                    self.assertEqual(current.n_frames, len(meta['timeline']))
                    for i, row in enumerate(meta['timeline']):
                        prior.seek(i)
                        current.seek(i)
                        expected = Image.new('RGBA', (expected_width, prior.height))
                        expected.paste(canonical(prior), (left_margin, 0))
                        self.assertEqual(canonical(current).tobytes(), expected.tobytes())
                        self.assertEqual(current.info['duration'], prior.info['duration'])
                        clip = meta['clips'][row['clip'] - 1]
                        frame = clip['frames'][row['frame'] - 1]
                        with Image.open(frame['path']) as source:
                            expected_png = Image.new('RGBA', current.size)
                            expected_png.paste(canonical(source), tuple(clip['offset']))
                        self.assertEqual(row['png_visible_sha256'], digest(expected_png.tobytes()))
                self.assertEqual(sequence.inspect(self.plan, output)['sequence_sha256'], result['sequence_sha256'])

    def test_centering_requires_a_boolean_and_obeys_the_limits_after_padding(self):
        clips = [self.clip(range(4)), self.clip(range(4, 8))]
        for invalid in [1, 0, 'true', None]:
            with self.subTest(invalid=invalid):
                self.plan_for(clips, center_pivot_x=invalid)
                with self.assertRaisesRegex(WorkflowError, 'SEQUENCE_PLAN_INVALID'):
                    sequence.compose(self.plan, self.output)
        off_center = [c | {'pivot': [0, 44]} for c in clips]
        self.plan_for(off_center, center_pivot_x=True)
        with patch.object(sequence, 'MAX_SEQUENCE_PIXELS', 40 * 48 * 8):
            with self.assertRaisesRegex(WorkflowError, 'SEQUENCE_SIZE_LIMIT'):
                sequence.compose(self.plan, self.output)
        wide = self.clip(range(4), width=2100) | {'pivot': [0, 44]}
        self.plan_for([wide, wide], center_pivot_x=True)
        with self.assertRaisesRegex(WorkflowError, 'SEQUENCE_SIZE_LIMIT'):
            sequence.compose(self.plan, self.output)
        self.assertFalse(self.output.exists())

    def test_centering_disabled_preserves_an_approved_package_and_centered_even_width_needs_no_padding(self):
        clips = [self.clip(range(4)), self.clip(range(4, 8))]
        self.plan_for(clips)
        original = sequence.compose(self.plan, self.output)
        report = write(self.root / 'report.json', self.reviewed(original))
        self.assertTrue(sequence.review(self.plan, self.output, report)['delivery_allowed'])
        before = {p.name: p.read_bytes() for p in self.output.iterdir() if p.is_file()}
        self.plan_for(clips, center_pivot_x=False)
        self.assertEqual(sequence.inspect(self.plan, self.output)['sequence_sha256'], original['sequence_sha256'])
        self.assertTrue(sequence.compose(self.plan, self.output)['delivery_allowed'])
        self.assertEqual({p.name: p.read_bytes() for p in self.output.iterdir() if p.is_file()}, before)
        self.plan_for(clips, center_pivot_x=True)
        centered = self.root / 'already-centered'
        centered_result = sequence.compose(self.plan, centered)
        self.assertNotEqual(centered_result['sequence_sha256'], original['sequence_sha256'])
        self.assertEqual(read(centered / 'sequence.json')['canvas'], [40, 48])
        self.assertEqual((centered / 'preview.gif').read_bytes(), before['preview.gif'])

    def test_replacing_a_clip_preserves_the_playback_of_accepted_frames_in_the_previous_layout(self):
        old_walk = self.clip(range(4)) | {'pivot': [14, 41]}
        accepted = self.clip(range(4, 8), ms=150, action='attack')
        self.plan_for([old_walk, accepted], center_pivot_x=True)
        sequence.compose(self.plan, self.output)
        old = read(self.output / 'sequence.json')
        layout = {key: old[key] for key in ('canvas', 'pivot')}
        new_walk = self.clip(range(8, 12))
        self.plan_for([new_walk, accepted], center_pivot_x=True, retained_layout=layout)
        replacement = self.root / 'replacement'
        sequence.compose(self.plan, replacement)
        revised = read(replacement / 'sequence.json')
        self.assertEqual({key: revised[key] for key in layout}, layout)
        self.assertEqual(revised['clips'][1]['offset'], old['clips'][1]['offset'])
        with Image.open(self.output / 'preview.gif') as a, Image.open(replacement / 'preview.gif') as b:
            for i in range(4, 8):
                a.seek(i)
                b.seek(i)
                self.assertEqual(canonical(a).tobytes(), canonical(b).tobytes())
                self.assertEqual(a.info['duration'], b.info['duration'])

    def test_retained_layout_refuses_missing_space_wrong_center_and_invalid_coordinates(self):
        clips = [self.clip(range(4)), self.clip(range(4, 8))]
        for layout in (None, {'canvas': [40, 48]}, {'canvas': [39, 48], 'pivot': [19, 44]},
                       {'canvas': [48, 48], 'pivot': [20, 44]}, {'canvas': [40, 52], 'pivot': [20, 43]},
                       {'canvas': [True, 48], 'pivot': [20, 44]}):
            with self.subTest(layout=layout):
                self.plan_for(clips, center_pivot_x=True, retained_layout=layout)
                with self.assertRaisesRegex(WorkflowError, 'SEQUENCE_LAYOUT_INVALID'):
                    sequence.compose(self.plan, self.output)

    def test_live_approval_changed_set_different_character_and_wrong_facing_are_blocked(self):
        first = self.clip(range(4))
        candidate = self.clip(range(4, 8), approve=False)
        invalid = copy.deepcopy(first)
        invalid['artifact_set_sha256'] = '0' * 64
        other_source = self.root / 'different.png'
        Image.new('RGBA', (40, 48), (180, 40, 30, 255)).save(other_source)
        for other, reason in [(candidate, 'CLIP_APPROVAL_REQUIRED'), (invalid, 'CLIP_CHANGED'),
                              (self.clip(range(4, 8), source=other_source), 'CHARACTER_MISMATCH'),
                              (self.clip(range(4, 8), orientation='right'), 'FACING_MISMATCH')]:
            with self.subTest(reason=reason):
                self.plan_for([first, other])
                with self.assertRaisesRegex(WorkflowError, reason):
                    sequence.compose(self.plan, self.output)
                self.assertFalse((self.output / 'sequence.json').exists())
        wrong = copy.deepcopy(first); wrong['pivot'] = [-1, 0]
        self.plan_for([first, wrong])
        with self.assertRaisesRegex(WorkflowError, 'PIVOT_INVALID'):
            sequence.compose(self.plan, self.output)

    def test_review_requires_every_actual_neighbor_and_compact_does_not_claim_user_acceptance(self):
        clips = [self.clip(range(4)), self.clip(range(3, 7))]
        self.plan_for(clips)
        candidate = sequence.compose(self.plan, self.output)
        report = self.reviewed(candidate)
        path = self.root / 'review.json'
        for change in ('contacts', 'timing', 'hash', 'note', 'neighbors', 'transition'):
            wrong = copy.deepcopy(report)
            if change == 'contacts':
                wrong['joins'][0]['contacts'].pop()
            elif change == 'timing':
                wrong['played_at_recorded_timing'] = False
            elif change == 'hash':
                wrong['sequence_sha256'] = '2' * 64
            elif change == 'note':
                wrong['joins'][0]['contacts'][1]['support'] = ''
            elif change == 'transition':
                wrong['joins'][0]['contact_transition'] = ''
            else:
                wrong['joins'][0]['contacts'][0]['frame'] = 18
            with self.subTest(change=change):
                with self.assertRaisesRegex(WorkflowError, 'REVIEW'):
                    sequence.review(self.plan, self.output, write(path, wrong))
                self.assertFalse(sequence.inspect(self.plan, self.output)['delivery_allowed'])
        ok = sequence.review(self.plan, self.output, write(path, report))
        self.assertEqual(ok['state'], 'SEQUENCE_READY_FOR_DELIVERY')
        self.assertFalse(ok['human_acceptance'])
        self.assertTrue(sequence.review(self.plan, self.output, path)['delivery_allowed'])
        self.assertTrue(sequence.compose(self.plan, self.output)['delivery_allowed'])
        # A reviewed individual clip may subsequently be rejected with a live, hash-bound report.
        run = read(clips[1]['run_manifest'])
        withdrawn = read(run['visual_review']['path'])
        withdrawn['decision'] = 'reject'
        withdrawn['checks']['motion'] = {'status': 'fail', 'notes': 'Test withdrawal for the current clip.'}
        outcome = workflow.record_visual_review(clips[1]['run_manifest'], write(path, withdrawn))
        self.assertEqual(outcome['state'], 'VISUAL_REJECTED')
        with self.assertRaisesRegex(WorkflowError, 'CLIP_APPROVAL_REQUIRED'):
            sequence.inspect(self.plan, self.output)

    def test_conflicting_destination_changed_frame_and_review_tampering_are_detected(self):
        clips = [self.clip(range(4)), self.clip(range(4, 8))]
        self.plan_for(clips)
        self.output.mkdir()
        collision = self.output / 'join-01.png'
        collision.write_bytes(b'owned by someone else')
        with self.assertRaisesRegex(WorkflowError, 'OUTPUT_CONFLICT'):
            sequence.compose(self.plan, self.output)
        self.assertEqual(collision.read_bytes(), b'owned by someone else')
        self.assertFalse((self.output / 'preview.gif').exists())
        collision.unlink()
        candidate = sequence.compose(self.plan, self.output)
        initial_gif = (self.output / 'preview.gif').read_bytes()
        self.assertEqual(sequence.compose(self.plan, self.output)['sequence_sha256'], candidate['sequence_sha256'])
        self.assertEqual((self.output / 'preview.gif').read_bytes(), initial_gif)
        report = self.reviewed(candidate, 'reject')
        rejected = sequence.review(self.plan, self.output, write(self.root / 'review.json', report))
        self.assertEqual(rejected['state'], 'SEQUENCE_REJECTED')
        with self.assertRaisesRegex(WorkflowError, 'OUTPUT_CONFLICT'):
            sequence.review(self.plan, self.output, write(self.root / 'review.json', self.reviewed(candidate)))
        (self.output / 'seam-review.json').write_text('{}')
        with self.assertRaisesRegex(WorkflowError, 'REVIEW'):
            sequence.inspect(self.plan, self.output)
        manifest = read(clips[0]['run_manifest'])
        Path(manifest['artifact_paths']['frames'][0]).write_bytes(b'changed')
        with self.assertRaisesRegex(WorkflowError, 'CLIP'):
            sequence.compose(self.plan, self.output)
        self.assertEqual((self.output / 'preview.gif').read_bytes(), initial_gif)

    def test_exact_gif_holds_keep_both_delays_and_more_than_255_colors_across_frames(self):
        frames = []
        for shift in (0, 0, 91):
            frame = Image.new('RGBA', (20, 20), (50, 60, 75, 0))
            for n in range(180):
                frame.putpixel((n % 18 + 1, n // 18 + 1), (n, (n + shift) % 256, shift, 255))
            frames.append(frame)
        result = sequence.encode_preview(frames, [100, 150, 100])
        with Image.open(io.BytesIO(result)) as gif:
            self.assertEqual(gif.n_frames, 3)
            for i, (expected, delay) in enumerate(zip(frames, (100, 150, 100))):
                gif.seek(i)
                self.assertEqual(gif.info['duration'], delay)
                self.assertEqual(canonical(gif).tobytes(), canonical(expected).tobytes())

    def test_approval_withdrawn_while_rendering_never_publishes_a_stale_sequence(self):
        first, second = self.clip(range(4)), self.clip(range(4, 8))
        self.plan_for([first, second])
        real_render = sequence._render

        def withdraw(*args):
            result = real_render(*args)
            manifest = read(second['run_manifest'])
            report = read(manifest['visual_review']['path'])
            report['decision'] = 'reject'
            report['checks']['motion'].update(status='fail', notes='Current clip approval withdrawn during rendering.')
            state = workflow.record_visual_review(second['run_manifest'], write(self.root / 'withdraw.json', report))
            self.assertEqual(state['state'], 'VISUAL_REJECTED')
            return result

        with patch.object(sequence, '_render', side_effect=withdraw):
            with self.assertRaisesRegex(WorkflowError, 'CLIP_APPROVAL_REQUIRED'):
                sequence.compose(self.plan, self.output)
        self.assertFalse((self.output / 'sequence.json').exists())
        self.assertFalse((self.output / 'preview.gif').exists())

    def test_interrupted_candidate_and_review_recover_only_matching_bytes(self):
        self.plan_for([self.clip(range(4)), self.clip(range(4, 8))])
        original = sequence._publish

        def interrupted_on(name):
            def publish(path, data):
                if path.name == name:
                    raise OSError('synthetic interruption')
                original(path, data)
            return publish

        with patch.object(sequence, '_publish', side_effect=interrupted_on('sequence.json')):
            with self.assertRaisesRegex(OSError, 'interruption'):
                sequence.compose(self.plan, self.output)
        preview = (self.output / 'preview.gif').read_bytes()
        with self.assertRaisesRegex(WorkflowError, 'SEQUENCE_OUTPUT_MISSING'):
            sequence.inspect(self.plan, self.output)
        result = sequence.compose(self.plan, self.output)
        self.assertEqual(preview, (self.output / 'preview.gif').read_bytes())
        path = write(self.root / 'review.json', self.reviewed(result))
        with patch.object(sequence, '_publish', side_effect=interrupted_on('review-receipt.json')):
            with self.assertRaisesRegex(OSError, 'interruption'):
                sequence.review(self.plan, self.output, path)
        self.assertFalse(sequence.inspect(self.plan, self.output)['delivery_allowed'])
        self.assertTrue(sequence.review(self.plan, self.output, path)['delivery_allowed'])

    def test_optional_export_directory_is_checked_against_the_live_artifacts_and_review(self):
        first, second = self.clip(range(4)), self.clip(range(4, 8))
        export = self.root / 'approved-export'
        self.assertTrue(workflow.export_artifacts(first['run_manifest'], export)['delivery_allowed'])
        first['export_directory'] = str(export)
        self.plan_for([first, second])
        result = sequence.compose(self.plan, self.output)
        self.assertEqual(read(result['sequence_manifest'])['clips'][0]['preview']['path'], str(export / 'preview.gif'))
        (export / 'visual-review.json').write_text('{}')
        with self.assertRaisesRegex(WorkflowError, 'CLIP_EXPORT_CHANGED'):
            sequence.inspect(self.plan, self.output)

    def test_turn_connects_original_walk_to_historical_attack_made_from_the_exact_front_snapshot(self):
        import sprite_view_guides as guides
        from sheet_workflow_state import scope_sha

        reference = {'source_point': [20, 44]}
        walk = sequence._pin(self.clip(range(4)), self.root, reference)
        front = self.root / 'front.png'
        with Image.open(self.source) as image:
            image.putpixel((22, 9), (230, 127, 15, 255)); image.save(front)
        attack = sequence._pin(self.clip(range(4, 8), action='attack', orientation='front', source=front), self.root, reference)
        original_sha = digest(self.source.read_bytes())
        reports = {}
        for facing, path in [('left', self.source), ('front', front)]:
            report = {'original_sha256': original_sha, 'guide_sha256': digest(path.read_bytes()),
                      'source_orientation': 'left', 'orientation': facing, 'support': 'left_contact',
                      'identity': 'Synthetic character with the same red shoulder patch.',
                      'angle': 'The fixture deliberately marks the orientation on the shoulder.',
                      'support_observation': 'The left support point is held at the same floor plane.',
                      'anchors': [{'name': 'head', 'original': [[15, 6], [25, 6]], 'guide': [[15, 6], [25, 6]]},
                                  {'name': 'torso', 'original': [[20, 10], [20, 30]], 'guide': [[20, 10], [20, 30]]}],
                      'equipment': []}
            reports[facing] = report
            guides.register(self.root / 'guides', self.source, path, report)
        request = {'action': 'walk_turn', 'start_orientation': 'left', 'orientation': 'front'}
        request['view_guides'], _, missing = guides.resolve(self.source, request, {'guide_library': self.root / 'guides'})
        self.assertEqual(missing, [])
        start, end, views = sequence._clip_views(request, original_sha)
        self.assertEqual((start, end), ('left', 'front'))
        self.assertEqual(views['end'].get('review_sha256'), scope_sha(reports['front']))
        self.assertEqual(views['end'].get('support'), 'left_contact')
        turn = dict(source=walk['source'], action='walk_turn', start_orientation=start, orientation=end, view_guides=views)
        clips = [walk, turn, attack]
        self.assertEqual(sequence._connect(clips), original_sha)
        self.assertEqual(attack['identity_reference'], {'kind': 'reviewed_view_snapshot', 'clip': 2, 'role': 'end',
                                                        'sha256': digest(front.read_bytes())})
        # A similar pose, the same filename, or a guide for a different view does not prove identity.
        wrong = {**attack, 'source': {'sha256': '0' * 64}}
        with self.assertRaisesRegex(WorkflowError, 'CHARACTER_MISMATCH'):
            sequence._connect([walk, turn, wrong])
        with self.assertRaisesRegex(WorkflowError, 'FACING_MISMATCH|CHARACTER_MISMATCH'):
            sequence._connect([walk, turn, {**attack, 'start_orientation': 'back', 'orientation': 'back'}])

    def test_cli_returns_a_reproducible_bundle_and_rejects_incomplete_reference(self):
        first, second = self.clip(range(4)), self.clip(range(4, 8))
        self.plan_for([first, second])
        command = [sys.executable, '-B', str(Path(__file__).with_name('sprite_sequence.py')),
                   'compose', '--plan', str(self.plan), '--output', str(self.output)]
        done = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertEqual(json.loads(done.stdout)['state'], 'SEQUENCE_REVIEW_REQUIRED')
        second.pop('artifact_set_sha256')
        self.plan_for([first, second])
        bad = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertFalse(json.loads(bad.stdout)['delivery_allowed'])


if __name__ == '__main__':
    unittest.main()
