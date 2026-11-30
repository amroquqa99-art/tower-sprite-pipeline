"""Offline rigid-edit verifier: actual pixels and GIFs, no provider fixtures."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from PIL import Image, ImageDraw
from test_sheet_gif import exact_gif_fixture


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class LocalRigidEditTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.parent = self.root / 'parent-context.json'
        self.parent.write_text(json.dumps({'state': 'VISUAL_REJECTED', 'checks': {'rigid_piece': 'fail'}}))
        self.source = self.root / 'source.png'
        source = Image.new('RGBA', (20, 20))
        ImageDraw.Draw(source).rectangle((3, 3, 8, 5), fill=(180, 180, 180, 255))
        source.save(self.source)
        self.reference_mask = self.root / 'reference-mask.png'
        mask = Image.new('L', (20, 20))
        ImageDraw.Draw(mask).rectangle((3, 3, 8, 5), fill=255)
        mask.save(self.reference_mask)
        frames = []
        parent_frames = []
        self.rows = []
        palette = [0, 0, 0, 50, 100, 150, 180, 180, 180, 220, 40, 40] + [0] * (768 - 12)
        for i in range(8):
            parent = Image.new('P', (32, 32), 255)
            parent.putpalette(palette)
            draw = ImageDraw.Draw(parent)
            draw.rectangle((8, 16, 20, 27), fill=1)
            draw.rectangle((10 + i % 3, 5, 17 + i % 3, 7), fill=2)
            corrected = parent.copy()
            d = ImageDraw.Draw(corrected)
            d.rectangle((10 + i % 3, 5, 17 + i % 3, 7), fill=255)
            d.rectangle((10 + i % 3, 5, 15 + i % 3, 7), fill=2)
            parent_frames.append(parent)
            frames.append(corrected)
            pp = self.root / f'parent-{i}.png'
            cp = self.root / f'child-{i}.png'

            def rgba(frame):
                result = frame.convert('RGBA')
                result.putalpha(frame.point(lambda p: 0 if p == 255 else 255, 'L'))
                return result
            rgba(parent).save(pp)
            rgba(corrected).save(cp)
            intervention = Image.new('L', (32, 32))
            ImageDraw.Draw(intervention).rectangle((9, 4, 21, 9), fill=255)
            mp = self.root / f'mask-{i}.png'
            intervention.save(mp)
            hm = Image.new('L', (32, 32))
            ImageDraw.Draw(hm).rectangle((10 + i % 3, 5, 15 + i % 3, 7), fill=255)
            hp = self.root / f'head-{i}.png'
            hm.save(hp)
            self.rows.append({
                'frame': i + 1,
                'parent_png': self.ref(pp),
                'corrected_png': self.ref(cp),
                'mask_png': self.ref(mp),
                'head_mask_png': self.ref(hp),
                'normal': [1, 0],
                'head_roi': [9, 4, 22, 10],
                'head_colors': [[180, 180, 180]],
            })
        self.indexed_frames = frames
        self.parent_indexed_frames = parent_frames
        self.gif = self.root / 'candidate.gif'
        self.gif.write_bytes(exact_gif_fixture(frames, duration=100))
        self.parent_gif = self.root / 'parent.gif'
        self.parent_gif.write_bytes(exact_gif_fixture(parent_frames, duration=100))
        self.evidence = self.root / 'evidence.json'
        self.data = {
            'schema': 'local_rigid_edit_candidate_v1',
            'parent_context': self.ref(self.parent),
            'parent_gif': self.ref(self.parent_gif),
            'candidate_gif': self.ref(self.gif),
            'frame_ms': 100,
            'loop': False,
            'reference': {
                'source': self.ref(self.source),
                'source_box': [0, 0, 20, 20],
                'metal_mask_png': self.ref(self.reference_mask),
                'normal': [1, 0],
            },
            'frames': self.rows,
        }
        self.save()

    def ref(self, path):
        return {'path': str(path), 'sha256': digest(path)}

    def save(self):
        self.evidence.write_text(json.dumps(self.data))

    def module(self):
        import importlib.util
        self.assertIsNotNone(importlib.util.find_spec('local_rigid_edit_review'), 'A faithful offline correction must have its own review/export route')
        import local_rigid_edit_review
        return local_rigid_edit_review

    def review(self, result, decision='pass'):
        checks = (
            'identity', 'scale', 'orientation', 'framing', 'background',
            'motion', 'loop', 'rigid_piece', 'grip', 'edit_scope',
        )
        report = {
            'schema': 'local_rigid_edit_review_v1',
            'evidence_sha256': result['evidence_sha256'],
            'artifact_set_sha256': result['artifact_set_sha256'],
            'decision': decision,
            'checks': {
                name: {
                    'status': 'fail' if decision == 'reject' and name == 'rigid_piece' else 'pass',
                    'notes': 'Inspected every pose and the original evidence at native pixels.',
                }
                for name in checks
            },
            'reference_notes': 'Compared the actual source metal support normal to the handle axis.',
            'frame_findings': [
                {
                    'frame': frame,
                    'rigid_piece_consistent': True,
                    'grip_preserved': True,
                    'motion_continuity': True,
                    'edit_mask_correct': True,
                    'notes': 'Metal remains rigid; grip and motion preserve the original pose.',
                }
                for frame in range(1, result['frame_count'] + 1)
            ],
        }
        path = self.root / 'review.json'
        path.write_text(json.dumps(report))
        return path

    def test_fresh_review_is_required_even_with_rejected_parent_then_verified_export(self):
        module = self.module()
        before = self.parent.read_bytes()
        result = module.verify_candidate(self.evidence)
        self.assertFalse(result['delivery_allowed'])
        self.assertEqual(result['reference_support_rounded'], '5.0')
        review = self.review(result)
        approved = module.verify_candidate(self.evidence, review)
        self.assertTrue(approved['delivery_allowed'], approved)
        self.assertFalse(approved['parent_approval_inherited'])
        out = self.root / 'export'
        exported = module.export_candidate(self.evidence, review, out)
        self.assertTrue(exported['delivery_allowed'], exported)
        self.assertEqual((out / 'candidate.gif').read_bytes(), self.gif.read_bytes())
        self.assertEqual(before, self.parent.read_bytes())
        self.assertTrue(module.export_candidate(self.evidence, review, out)['delivery_allowed'])

    def test_global_parent_pass_never_replaces_new_review(self):
        module = self.module()
        self.parent.write_text(json.dumps({'state': 'READY_FOR_DELIVERY', 'delivery_allowed': True}))
        self.data['parent_context'] = self.ref(self.parent)
        self.save()
        self.assertFalse(module.verify_candidate(self.evidence)['delivery_allowed'])

    def test_pixels_outside_intervention_and_gif_changes_outside_intervention_block(self):
        module = self.module()
        p = Path(self.rows[0]['corrected_png']['path'])
        with Image.open(p) as im:
            image = im.convert('RGBA')
        image.putpixel((12, 20), (99, 88, 77, 255))
        image.save(p)
        self.rows[0]['corrected_png'] = self.ref(p)
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'PNG_EDIT_OUTSIDE_MASK')

    def test_projected_support_and_actual_gif_head_mask_are_enforced(self):
        module = self.module()
        self.rows[0]['normal'] = [0, 1]
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'RIGID_SUPPORT_MISMATCH')
        self.rows[0]['normal'] = [1, 0]
        self.rows[0]['head_colors'] = [[220, 40, 40]]
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'HEAD_MASK_GIF_MISMATCH')

    def test_input_and_review_tampering_and_export_conflict_block(self):
        module = self.module()
        r = module.verify_candidate(self.evidence)
        review = self.review(r)
        self.data['reference']['normal'] = [-1, 0]
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence, review)['block_reason'], 'REVIEW_STALE')
        self.save()
        r = module.verify_candidate(self.evidence)
        review = self.review(r)
        out = self.root / 'conflict'
        out.mkdir()
        (out / 'candidate.gif').write_bytes(b'user file')
        self.assertEqual(module.export_candidate(self.evidence, review, out)['block_reason'], 'OUTPUT_CONFLICT')
        self.assertEqual((out / 'candidate.gif').read_bytes(), b'user file')

    def test_gif_representation_cannot_change_outside_the_edit_mask(self):
        module = self.module()
        frames = [frame.copy() for frame in self.indexed_frames]
        frames[0].putpixel((12, 20), 3)
        self.gif.write_bytes(exact_gif_fixture(frames, duration=100))
        self.data['candidate_gif'] = self.ref(self.gif)
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'GIF_EDIT_OUTSIDE_MASK')

    def test_gif_timing_alpha_and_visible_edit_rgb_are_exact(self):
        module = self.module()
        for kind, code in [('time', 'GIF_CONTRACT_MISMATCH'), ('alpha', 'GIF_PNG_ALPHA_MISMATCH'), ('rgb', 'GIF_PNG_EDIT_RGB_MISMATCH')]:
            with self.subTest(kind=kind):
                frames = [frame.copy() for frame in self.indexed_frames]
                if kind != 'time':
                    frames[0].putpixel((11, 6), 255 if kind == 'alpha' else 3)
                self.gif.write_bytes(exact_gif_fixture(frames, duration=150 if kind == 'time' else 100))
                self.data['candidate_gif'] = self.ref(self.gif)
                self.save()
                self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], code)

    def test_support_is_projected_pixel_span_not_euclidean_annotation_distance(self):
        module = self.module()
        image = Image.new('RGBA', (10, 10))
        mask = Image.new('L', (10, 10))
        for x, y, alpha in ((2, 3, 255), (6, 5, 128), (9, 9, 127)):
            image.putpixel((x, y), (120, 120, 120, alpha))
            mask.putpixel((x, y), 255)
        self.assertAlmostEqual(module.support_width(image, mask, [0.6, 0.8]), 4.0)
        self.assertEqual(module._rounded(159.464869), '159.5')

    def test_hash_tamper_and_malformed_or_rejected_fresh_reviews_cannot_export(self):
        module = self.module()
        result = module.verify_candidate(self.evidence)
        review = self.review(result)
        report = json.loads(review.read_text())
        report['frame_findings'][0] = None
        review.write_text(json.dumps(report))
        self.assertEqual(module.verify_candidate(self.evidence, review)['block_reason'], 'LOCAL_REVIEW_INVALID')
        rejected = self.review(result, 'reject')
        self.assertFalse(module.export_candidate(self.evidence, rejected, self.root / 'rejected')['delivery_allowed'])
        self.assertFalse((self.root / 'rejected').exists())
        self.gif.write_bytes(b'tampered')
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'INPUT_HASH_MISMATCH')

    def test_export_parent_path_conflict_is_preflighted_before_any_file_copy(self):
        module = self.module()
        result = module.verify_candidate(self.evidence)
        review = self.review(result)
        out = self.root / 'conflict-dir'
        out.mkdir()
        (out / 'provenance').write_bytes(b'existing user file')
        response = module.export_candidate(self.evidence, review, out)
        self.assertEqual(response['block_reason'], 'OUTPUT_CONFLICT')
        self.assertFalse((out / 'evidence.json').exists())

    def test_public_cli_preserves_eight_100ms_loop_and_requires_fresh_report(self):
        module = self.module()
        self.data['loop'] = True
        self.gif.write_bytes(exact_gif_fixture(self.indexed_frames, duration=100, loop=True))
        self.parent_gif.write_bytes(exact_gif_fixture(self.parent_indexed_frames, duration=100, loop=True))
        self.data['candidate_gif'] = self.ref(self.gif)
        self.data['parent_gif'] = self.ref(self.parent_gif)
        self.save()
        command = [sys.executable, '-B', module.__file__]
        verified = subprocess.run(command + ['verify', '--evidence', str(self.evidence)], capture_output=True, text=True, timeout=30)
        self.assertEqual(verified.returncode, 0, verified.stderr)
        result = json.loads(verified.stdout)
        self.assertFalse(result['delivery_allowed'])
        review = self.review(result)
        out = self.root / 'cli-export'
        exported = subprocess.run(command + ['export', '--evidence', str(self.evidence), '--review', str(review), '--output-dir', str(out)], capture_output=True, text=True, timeout=30)
        self.assertEqual(exported.returncode, 0, exported.stderr)
        self.assertTrue(json.loads(exported.stdout)['delivery_allowed'])
        with Image.open(out / 'candidate.gif') as gif:
            self.assertEqual(gif.n_frames, 8)
            self.assertEqual(gif.info['loop'], 0)
            for i in range(8):
                gif.seek(i)
                self.assertEqual(gif.info['duration'], 100)

    def test_declared_or_inferred_frame_count_and_alternate_cadence(self):
        module = self.module()
        self.data['frames'] = self.rows[:4]
        self.data['frame_ms'] = 120
        self.gif.write_bytes(exact_gif_fixture(self.indexed_frames[:4], duration=120))
        self.parent_gif.write_bytes(exact_gif_fixture(self.parent_indexed_frames[:4], duration=120))
        self.data['candidate_gif'] = self.ref(self.gif)
        self.data['parent_gif'] = self.ref(self.parent_gif)
        for explicit in (False, True):
            with self.subTest(explicit=explicit):
                if explicit:
                    self.data['frame_count'] = 4
                self.save()
                result = module.verify_candidate(self.evidence)
                self.assertEqual(result.get('frame_count'), 4, result)
                self.assertEqual(result['frame_ms'], 120)
                review = self.review(result)
                out = self.root / f'cadence-{explicit}'
                self.assertTrue(module.export_candidate(self.evidence, review, out)['delivery_allowed'])
                with Image.open(out / 'candidate.gif') as gif:
                    self.assertEqual(gif.n_frames, 4)
                    for i in range(4):
                        gif.seek(i)
                        self.assertEqual(gif.info['duration'], 120)
        self.data['frame_count'] = 5
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'EVIDENCE_INVALID')

    def test_export_destination_cannot_overwrite_any_original(self):
        module = self.module()
        result = module.verify_candidate(self.evidence)
        review = self.review(result)
        before = {p: p.read_bytes() for p in self.root.iterdir() if p.is_file()}
        self.assertEqual(module.export_candidate(self.evidence, review, self.root)['block_reason'], 'OUTPUT_OVERLAPS_INPUT')
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir() if p.is_file()})

    def test_optional_underlay_excludes_shared_clothing_color_inside_head_roi(self):
        module = self.module()
        frame_index = 4
        self.indexed_frames[frame_index].putpixel((12, 20), 2)
        self.parent_indexed_frames[frame_index].putpixel((12, 20), 2)
        self.gif.write_bytes(exact_gif_fixture(self.indexed_frames, duration=100))
        self.parent_gif.write_bytes(exact_gif_fixture(self.parent_indexed_frames, duration=100))
        row = self.rows[frame_index]
        row['head_roi'] = [9, 4, 22, 24]
        for gif_path, role in ((self.gif, 'corrected_png'), (self.parent_gif, 'parent_png')):
            with Image.open(gif_path) as gif:
                gif.seek(frame_index)
                gif.convert('RGBA').save(row[role]['path'])
            row[role] = self.ref(row[role]['path'])
        self.data['candidate_gif'] = self.ref(self.gif)
        self.data['parent_gif'] = self.ref(self.parent_gif)
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'HEAD_MASK_GIF_MISMATCH')

        with Image.open(self.gif) as gif:
            gif.seek(frame_index)
            underlay = gif.convert('RGBA').crop(row['head_roi'])
        with Image.open(row['head_mask_png']['path']) as head:
            underlay.paste((0, 0, 0, 0), mask=head.crop(row['head_roi']))
        underlay_path = self.root / 'underlay-05.png'
        underlay.save(underlay_path)
        row['underlay_png'] = self.ref(underlay_path)
        self.save()
        result = module.verify_candidate(self.evidence)
        self.assertEqual(result['state'], 'LOCAL_EDIT_REVIEW_REQUIRED', result)
        out = self.root / 'underlay-export'
        exported = module.export_candidate(self.evidence, self.review(result), out)
        self.assertTrue(exported['delivery_allowed'], exported)
        self.assertEqual((out / 'provenance/underlay-05.png').read_bytes(), underlay_path.read_bytes())

    def test_rigid_provenance_requires_unit_scale_all_frames_and_constant_handedness(self):
        module = self.module()
        self.data['reference']['piece_png'] = self.ref(self.source)
        for index, row in enumerate(self.rows):
            row['rigid_map'] = {'linear': [[1, 0], [0, 1]], 'offset': [7 + index % 3, 2]}
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['state'], 'LOCAL_EDIT_REVIEW_REQUIRED')
        self.rows[0]['rigid_map']['linear'] = [[1.1, 0], [0, 1]]
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'RIGID_MAP_INVALID')
        self.rows[0]['rigid_map'] = {'linear': [[-1, 0], [0, 1]], 'offset': [18, 2]}
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'RIGID_HANDEDNESS_MISMATCH')
        self.rows[0].pop('rigid_map')
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'RIGID_MAP_REQUIRED')
        self.rows[0]['rigid_map'] = {'linear': [[1, 0], [0, 1]], 'offset': [7, 2]}
        with Image.open(self.source) as source:
            piece = source.convert('RGBA')
        piece.putpixel((0, 0), (180, 180, 180, 255))
        piece_path = self.root / 'incorrect-piece.png'
        piece.save(piece_path)
        self.data['reference']['piece_png'] = self.ref(piece_path)
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'REFERENCE_PIECE_MASK_MISMATCH')

    def test_rigid_rotation_pixel_centers_match_original_and_false_transfer_blocks(self):
        module = self.module()
        self.data['reference']['piece_png'] = self.ref(self.source)
        frames = [frame.copy() for frame in self.parent_indexed_frames]
        for index, row in enumerate(self.rows):
            translation = [20 + index % 3, 2]
            draw = ImageDraw.Draw(frames[index])
            draw.rectangle((10 + index % 3, 5, 17 + index % 3, 7), fill=255)
            head = Image.new('L', (32, 32))
            # Independent integer-center rotation of known source metal pixels.
            for source_y in range(3, 6):
                for source_x in range(3, 9):
                    x, y = -source_y + translation[0], source_x + translation[1]
                    frames[index].putpixel((x, y), 2)
                    head.putpixel((x, y), 255)
            head.save(row['head_mask_png']['path'])
            row['head_mask_png'] = self.ref(row['head_mask_png']['path'])
            mask = Image.new('L', (32, 32))
            ImageDraw.Draw(mask).rectangle((9, 4, 22, 12), fill=255)
            mask.save(row['mask_png']['path'])
            row['mask_png'] = self.ref(row['mask_png']['path'])
            row['head_roi'] = [9, 4, 23, 13]
            row['normal'] = [0, 1]
            row['rigid_map'] = {'linear': [[0, -1], [1, 0]], 'offset': translation}
        self.gif.write_bytes(exact_gif_fixture(frames, duration=100))
        self.data['candidate_gif'] = self.ref(self.gif)
        with Image.open(self.gif) as gif:
            for index, row in enumerate(self.rows):
                gif.seek(index)
                gif.convert('RGBA').save(row['corrected_png']['path'])
                row['corrected_png'] = self.ref(row['corrected_png']['path'])
        self.save()
        result = module.verify_candidate(self.evidence)
        self.assertEqual(result['state'], 'LOCAL_EDIT_REVIEW_REQUIRED', result)
        self.assertTrue(result.get('rigid_geometry_verified'))
        self.rows[0]['rigid_map']['offset'][0] += 1
        self.save()
        self.assertEqual(module.verify_candidate(self.evidence)['block_reason'], 'RIGID_MASK_MISMATCH')

if __name__ == '__main__':
    unittest.main()
