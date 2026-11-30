import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw
import sheet_video
from sheet_video import prepare_source, sample_video, resolve_ffmpeg, VideoError
try:
    FFMPEG=Path(resolve_ffmpeg())
except VideoError:
    FFMPEG=None
class VideoTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def video(self, flat=False):
        if FFMPEG is None:self.skipTest('FFmpeg unavailable; configure TOWER_SPRITE_FFMPEG_EXE')
        for i in range(96):
            im=Image.new('RGB',(128,128),(110,110,110));d=ImageDraw.Draw(im);k=0 if flat else i%24
            d.rectangle((35,20,85,70),fill=(180,60,70));d.rectangle((25+k,75,38+k,110),fill=(40,150,210));d.rectangle((85-k,75,98-k,110),fill=(210,150,30));im.save(self.root/f'input-{i:03d}.png')
        raw=self.root/'fixture.mp4';r=subprocess.run([str(FFMPEG),'-nostdin','-v','error','-framerate','24','-i',str(self.root/'input-%03d.png'),'-c:v','libx264','-pix_fmt','yuv420p',str(raw)],capture_output=True,timeout=30);self.assertEqual(r.returncode,0);return raw
    def test_prepare_preserves_original_and_gray_transform(self):
        p=self.root/'original.png';im=Image.new('RGBA',(300,600));ImageDraw.Draw(im).rectangle((20,20,280,580),fill=(200,40,60,255));im.save(p);before=p.read_bytes();r=prepare_source(p,self.root/'prepared.png',pixel_art=True);self.assertEqual(before,p.read_bytes());self.assertEqual(r['original_sha256'],hashlib.sha256(before).hexdigest())
        with Image.open(r['path']) as out:self.assertEqual(out.size,(1024,1024));self.assertEqual(out.getpixel((0,0)),(110,110,110))
    def test_real_loop_period_distinct_full_frames_and_recovery(self):
        raw=self.video();r=sample_video(raw,self.root/'sample',ffmpeg_exe=str(FFMPEG),frame_count=8,loop=True);self.assertEqual(r['selection']['period_frames'],24);self.assertEqual(r['selection']['analysis_frame_indices'],[24,27,30,33,36,39,42,45]);self.assertEqual(len(set(r['selection']['sample_times_seconds'])),8);self.assertEqual(len(r['frame_paths']),8);self.assertEqual(sample_video(raw,self.root/'sample',ffmpeg_exe=str(FFMPEG),frame_count=8,loop=True),r)
    def test_nonloop_and_explicit_cycle(self):
        raw=self.video();r=sample_video(raw,self.root/'nonloop',ffmpeg_exe=str(FFMPEG),frame_count=8,loop=False);self.assertIsNone(r['selection']['period_frames']);self.assertEqual(r['selection']['analysis_frame_indices'][0],0);self.assertEqual(r['selection']['analysis_frame_indices'][-1],95)
        r=sample_video(raw,self.root/'manual',ffmpeg_exe=str(FFMPEG),frame_count=8,loop=True,cycle_start_seconds=1,cycle_duration_seconds=1);self.assertEqual(r['selection']['analysis_frame_indices'],[24,27,30,33,36,39,42,45])
    def test_flat_video_rejected(self):
        with self.assertRaisesRegex(VideoError,'CYCLE_UNRELIABLE'):sample_video(self.video(flat=True),self.root/'flat',ffmpeg_exe=str(FFMPEG),frame_count=8,loop=True)

    def test_proposal_uses_measured_or_requested_window_without_writing_frames(self):
        raw = self.video()
        existing = set(self.root.iterdir())
        inputs = {'ffmpeg_exe': str(FFMPEG), 'frame_count': 8}
        self.assertEqual(sheet_video.propose_frame_indices(raw, loop=True, **inputs),
                         [24, 27, 30, 33, 36, 39, 42, 45])
        self.assertEqual(sheet_video.propose_frame_indices(raw, loop=False, **inputs),
                         [0, 14, 27, 41, 54, 68, 81, 95])
        self.assertEqual(sheet_video.propose_frame_indices(
            raw, loop=True, cycle_start_seconds=0.5, cycle_duration_seconds=1, **inputs),
            [12, 15, 18, 21, 24, 27, 30, 33])
        self.assertEqual(set(self.root.iterdir()), existing)

    def solid_video(self, colors, fps, name='colors.mkv'):
        if FFMPEG is None:self.skipTest('FFmpeg unavailable; configure TOWER_SPRITE_FFMPEG_EXE')
        raw = self.root / name
        result = subprocess.run([
            str(FFMPEG), '-nostdin', '-v', 'error', '-f', 'rawvideo',
            '-pixel_format', 'rgb24', '-video_size', '32x18', '-framerate', str(fps),
            '-i', 'pipe:0', '-c:v', 'ffv1', '-pix_fmt', 'bgr0', str(raw),
        ], input=b''.join(bytes(color) * (32 * 18) for color in colors),
            capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return raw

    def edge_video(self, controls=False):
        frames = []
        for index in range(32):
            frame = Image.new('RGB', (160, 160), (110, 110, 110))
            draw = ImageDraw.Draw(frame)
            draw.rectangle((52, 43, 100, 116), fill=(171, 71, 38))
            if controls:
                if 3 <= index < 9:
                    draw.rectangle((0, 130, 56, 139), fill=(54, 54, 54))  # cast shadow
                elif 9 <= index < 15:
                    draw.rectangle((0, 120, 159, 159), fill=(63, 87, 61))  # floor
                elif 15 <= index < 18:
                    for x in range(0, 160, 5):
                        draw.line((x, 0, x, 159), fill=(35, 70, 145), width=3)
                elif 18 <= index < 22:
                    draw.rectangle((0, 0, 159, 159), fill=(175, 75, 32))
                    for x in range(0, 160, 8):
                        draw.line((x, 0, x, 159), fill=(35, 70, 145), width=4)
                    for x in (0, 142):
                        for y in (0, 142):
                            draw.rectangle((x, y, x + 17, y + 17), fill=(110, 110, 110))
                else:
                    draw.point((0, 81), fill='white')
                    draw.line((159, 60, 159, 63), fill='black')  # no support inward
            elif 2 <= index < 6:
                draw.rectangle((0, 61, 70, 74), fill=(172, 66, 39))
            elif 8 <= index < 11:
                draw.rectangle((72, 0, 80, 50), fill=(172, 66, 39))
            elif 17 <= index < 27:
                draw.rectangle((94, 66, 159, 80), fill=(172, 66, 39))
            elif index >= 29:
                draw.rectangle((76, 108, 86, 159), fill=(172, 66, 39))
            frames.append(frame.tobytes())
        return self.encode_rgb('controls.mp4' if controls else 'edge.mp4', (160, 160), frames)

    def encode_rgb(self, name, size, frames):
        if FFMPEG is None:self.skipTest('FFmpeg unavailable; configure TOWER_SPRITE_FFMPEG_EXE')
        raw = self.root / name
        result = subprocess.run([str(FFMPEG), '-nostdin', '-v', 'error', '-f', 'rawvideo',
            '-pixel_format', 'rgb24', '-video_size', f'{size[0]}x{size[1]}', '-framerate', '24', '-i', 'pipe:0',
            '-c:v', 'libx264', '-crf', '12', '-pix_fmt', 'yuv420p', str(raw)], input=b''.join(frames), capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return raw

    def test_preview_reports_localized_contacts_by_source_edge_and_merges_across_pages(self):
        raw = self.edge_video()
        with patch.object(sheet_video, '_ffmpeg', wraps=sheet_video._ffmpeg) as decoder:
            result = sheet_video.phase_preview(raw, self.root / 'preview', ffmpeg_exe=str(FFMPEG))
        self.assertEqual(decoder.call_count, 1)
        hints = result['preview'].get('edge_contact_hints', {})
        expected = [('left', 2, 5), ('top', 8, 10), ('right', 17, 26), ('bottom', 29, 31)]
        self.assertEqual([(r['edge'], r['first_frame_index'], r['last_frame_index']) for r in hints.get('ranges', [])], expected)
        self.assertIn('diagnostic', hints['limitation'].lower())
        self.assertEqual(sheet_video.phase_preview(raw, self.root / 'preview', ffmpeg_exe=str(FFMPEG)), result)

    def test_preview_abstains_on_noise_floor_shadow_and_complex_backgrounds(self):
        raw = self.edge_video(controls=True)
        result = sheet_video.phase_preview(raw, self.root / 'preview', ffmpeg_exe=str(FFMPEG))
        self.assertNotIn('edge_contact_hints', result['preview'])

    def test_letterbox_bars_are_excluded_before_checking_real_source_edges(self):
        for width, height in [(160, 96), (96, 160)]:
            with self.subTest(width=width):
                blank = Image.new('RGB', (width, height), (145, 150, 146))
                crossing = blank.copy()
                ImageDraw.Draw(crossing).rectangle((0, height // 2, width // 2, height // 2 + 9), fill=(155, 55, 35))
                raw = self.encode_rgb(f'box-{width}.mp4', blank.size, [image.tobytes() for image in (blank, crossing, crossing, blank)])
                result = sheet_video.phase_preview(raw, self.root / f'preview-{width}', ffmpeg_exe=str(FFMPEG))
                self.assertEqual(result['preview'].get('edge_contact_hints', {}).get('ranges'),
                                 [dict(edge='left', first_frame_index=1, last_frame_index=2)])

    def test_long_alternating_contact_report_bounds_the_number_of_ranges(self):
        blank = Image.new('RGB', (160, 160), (110, 110, 110))
        crossing = blank.copy()
        ImageDraw.Draw(crossing).rectangle((0, 60, 54, 72), fill=(192, 44, 58))
        raw = self.encode_rgb('alternating.mp4', blank.size, [crossing.tobytes(), blank.tobytes()] * 35)
        result = sheet_video.phase_preview(raw, self.root / 'preview', ffmpeg_exe=str(FFMPEG))
        hints = result['preview']['edge_contact_hints']
        self.assertEqual(len(hints['ranges']), 32)
        self.assertEqual(hints['additional_range_count'], 3)
        self.assertEqual(hints['ranges'][-1], dict(edge='left', first_frame_index=62, last_frame_index=62))

    def test_existing_preview_without_optional_diagnostics_keeps_its_original_bytes(self):
        raw = self.edge_video()
        out = self.root / 'preview'
        first = sheet_video.phase_preview(raw, out, ffmpeg_exe=str(FFMPEG))
        old = dict(first['preview'])
        old.pop('edge_contact_hints', None)
        path = Path(first['preview_path'])
        path.write_bytes(sheet_video.encoded(old))
        before = {p.name: p.read_bytes() for p in out.iterdir()}
        replayed = sheet_video.phase_preview(raw, out, ffmpeg_exe=str(FFMPEG))
        self.assertEqual(replayed['preview'], old)
        self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, before)

    def test_explicit_nonuniform_indices_extract_the_observed_24fps_frames(self):
        red, green, blue, yellow = (231, 39, 28), (49, 193, 51), (27, 79, 219), (226, 168, 47)
        raw = self.solid_video([red, green, blue, yellow] * 18, fps=12)
        indices = [1, 2, 7, 16, 21, 143]
        for loop in (True, False):
            with self.subTest(loop=loop):
                result = sample_video(raw, self.root / str(loop), ffmpeg_exe=str(FFMPEG),
                                      frame_count=6, loop=loop, frame_indices=indices)
                selection = result['selection']
                self.assertEqual(selection['selection_mode'], 'explicit_frame_indices')
                self.assertEqual(selection['analysis_frame_count'], 144)
                self.assertEqual(selection['analysis_frame_indices'], indices)
                self.assertEqual(selection['sample_times_seconds'], [index / 24 for index in indices])
                self.assertIsNone(selection['period_frames'])
                self.assertEqual(json.loads(Path(result['selection_path']).read_text()), selection)
                for path, expected in zip(result['frame_paths'], [red, green, yellow, red, blue, yellow], strict=True):
                    with Image.open(path) as frame:
                        self.assertEqual(frame.getpixel((frame.width // 2, frame.height // 2)), expected)

    def test_explicit_indices_require_count_order_integers_and_real_source_range(self):
        raw = self.solid_video([(7, 11, 13)] * 4, fps=12)
        invalid = ([0, 2], [0, 0, 2], [0, 2, 1], [-1, 2, 4], [0, 2, 8],
                   [0, True, 3], [0, 1.5, 4], '012', {'0': 0, '1': 1, '2': 2})
        out = self.root / 'sample'
        for indices in invalid:
            with self.subTest(indices=indices), self.assertRaisesRegex(VideoError, '^FRAME_INDICES_INVALID$'):
                sample_video(raw, out, ffmpeg_exe=str(FFMPEG), frame_count=3, loop=False,
                             frame_indices=indices)
        for window in ({'cycle_start_seconds': 0}, {'cycle_duration_seconds': 0.25},
                       {'cycle_start_seconds': 0, 'cycle_duration_seconds': 0.25}):
            with self.subTest(window=window), self.assertRaisesRegex(VideoError, '^CYCLE_OPTIONS_INVALID$'):
                sample_video(raw, out, ffmpeg_exe=str(FFMPEG), frame_count=3, loop=True,
                             frame_indices=[0, 2, 4], **window)
        self.assertFalse(out.exists())

    def test_preview_pages_cover_six_seconds_with_indices_matching_source_content(self):
        red, green, blue, yellow = (231, 39, 28), (49, 193, 51), (27, 79, 219), (226, 168, 47)
        raw = self.solid_video([red, green, blue, yellow] * 18, fps=12)
        raw_digest = hashlib.sha256(raw.read_bytes()).hexdigest()
        out = self.root / 'preview'
        result = sheet_video.phase_preview(raw, out, ffmpeg_exe=str(FFMPEG))
        preview = result['preview']
        self.assertEqual(preview['raw_sha256'], raw_digest)
        self.assertEqual(preview['analysis_fps'], 24)
        self.assertEqual(preview['analysis_frame_count'], 144)
        self.assertIs(preview['analysis_truncated'], False)
        ranges = [(page['first_frame_index'], page['last_frame_index']) for page in preview['pages']]
        self.assertEqual(ranges, [(0, 23), (24, 47), (48, 71), (72, 95), (96, 119), (120, 143)])
        for path, page in zip(result['page_paths'], preview['pages'], strict=True):
            self.assertEqual(Path(path), out / page['file'])
            self.assertEqual(page['sha256'], hashlib.sha256(Path(path).read_bytes()).hexdigest())
            with Image.open(path) as sheet:
                width, height = sheet.width // 6, sheet.height // 4
                for index, expected in [(0, red), (1, red), (2, green), (4, blue), (23, yellow)]:
                    x = (index % 6) * width + width // 2
                    y = (index // 6) * height + height // 2
                    self.assertEqual(sheet.getpixel((x, y)), expected)
                # The first two thumbnails show the identical source image. Their index labels differ.
                first = sheet.crop((0, 0, width, height))
                second = sheet.crop((width, 0, 2 * width, height))
                self.assertNotEqual(first.tobytes(), second.tobytes())
        self.assertEqual(json.loads(Path(result['preview_path']).read_text()), preview)
        self.assertEqual(sheet_video.phase_preview(raw, out, ffmpeg_exe=str(FFMPEG)), result)
        self.assertEqual(hashlib.sha256(raw.read_bytes()).hexdigest(), raw_digest)

    def test_long_preview_reports_bounded_coverage_and_true_last_selectable_index(self):
        raw = self.solid_video([(30, 90, 140)] * 31, fps=1)
        result = sheet_video.phase_preview(raw, self.root / 'long-preview', ffmpeg_exe=str(FFMPEG))
        preview = result['preview']
        self.assertTrue(preview['analysis_truncated'])
        self.assertEqual(preview['analysis_frame_count'], 720)
        self.assertEqual(preview['pages'][-1]['last_frame_index'], 719)
        self.assertEqual(len(result['page_paths']), 30)

    def test_conflicting_source_preserves_the_entire_previous_preview(self):
        red, blue = (240, 32, 30), (25, 64, 215)
        short = self.solid_video([red], fps=1)
        longer = self.solid_video([red, blue], fps=1, name='different.mkv')
        out = self.root / 'retained'
        sheet_video.phase_preview(short, out, ffmpeg_exe=str(FFMPEG))
        previous = {path.name: path.read_bytes() for path in out.iterdir()}
        with self.assertRaisesRegex(sheet_video.WorkflowError, '^OUTPUT_CONFLICT$'):
            sheet_video.phase_preview(longer, out, ffmpeg_exe=str(FFMPEG))
        self.assertEqual({path.name: path.read_bytes() for path in out.iterdir()}, previous)

    def test_audio_lead_in_does_not_fabricate_or_shift_visible_frame_indices(self):
        red, green, blue, yellow = (231, 39, 28), (49, 193, 51), (27, 79, 219), (226, 168, 47)
        video = self.solid_video([red, green, blue, yellow] * 6, fps=12)
        raw = self.root / 'delayed-video.mkv'
        mux = subprocess.run([
            str(FFMPEG), '-nostdin', '-v', 'error', '-itsoffset', '1', '-i', str(video),
            '-f', 'lavfi', '-i', 'anullsrc=r=8000:cl=mono', '-map', '0:v', '-map', '1:a',
            '-c:v', 'copy', '-c:a', 'pcm_s16le', '-t', '3', str(raw),
        ], capture_output=True, timeout=30)
        self.assertEqual(mux.returncode, 0, mux.stderr)
        preview = sheet_video.phase_preview(raw, self.root / 'preview', ffmpeg_exe=str(FFMPEG))
        self.assertEqual(preview['preview']['analysis_frame_count'], 48)
        self.assertEqual(sheet_video.propose_frame_indices(raw, ffmpeg_exe=str(FFMPEG),
                                                           frame_count=4, loop=False), [0, 16, 31, 47])
        selected = sample_video(raw, self.root / 'selected', ffmpeg_exe=str(FFMPEG), frame_count=4,
                                loop=False, frame_indices=[0, 2, 14, 47])
        self.assertEqual(selected['selection']['analysis_frame_count'], 48)
        for path, expected in zip(selected['frame_paths'], [red, green, yellow, yellow], strict=True):
            with Image.open(path) as frame:
                self.assertEqual(frame.getpixel((100, 100)), expected)
        with self.assertRaisesRegex(VideoError, '^FRAME_INDICES_INVALID$'):
            sample_video(raw, self.root / 'unavailable', ffmpeg_exe=str(FFMPEG),
                         frame_count=2, loop=True, frame_indices=[0, 48])

if __name__=='__main__':unittest.main()
