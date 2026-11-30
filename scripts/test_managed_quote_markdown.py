"""Independent receipt validation and pre-submission recovery, entirely offline."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generic_sprite_workflow as workflow
import sprite_task_bridge as bridge
from sheet_workflow_state import WorkflowError, encoded, sha_file
import test_sheet_task_workflow as fixtures


NANO_PRICING = ('Your request will cost **$0.08** per image. For **$1.00**, you can run this model **12** times. '
                '2K and 4K outputs will be charged at **1.5** times and **2** times the standard rate, respectively. '
                '0.5K (512px) resolution outputs will be charged at **0.75** times the standard rate. '
                'If web search is used, an additional **$0.015** will be charged. '
                'If high thinking is used, an additional **$0.002** will be charged. **Note: Pricing is subject to change.**')
H3_PROMOS = ('Billing is calculated per second of video generated. '
             'Through **October 31, 2026**, the **35%** promotional discount applies: '
             '**$0.0325** at **480p**, **$0.052** at **768p**, and **$0.104** at **1080p** per second. '
             'From **November 1 through November 15, 2026**, get **30% off** standard rates: '
             '**$0.035** at **480p**, **$0.056** at **768p**, and **$0.112** at **1080p** per second. '
             'During the November promotion, **5 seconds** of video at **768p** costs **$0.28**. ')
H3_STANDARD = ('From **November 16, 2026**, standard rates are **$0.05**, **$0.08**, and **$0.16** '
               'per second at **480p**, **768p**, and **1080p**, respectively.')
H3_PRICING = H3_PROMOS + H3_STANDARD + ' Contact your sales representative to discuss permanent discounted pricing.'

MARKDOWN_FETCH = '''
 if (scene.markdown && model === scene.markdown.model) {
  const canonical = 'https://fal.ai/models/' + model;
  if (url.startsWith('https://api.fal.ai/v1/models/pricing?')) return response({prices:[{
    endpoint_id:model, currency:'USD', unit:scene.markdown.unit, unit_price:scene.markdown.base
  }]});
  if (url === canonical) return new Response('<html><head><link rel="canonical" href="' + canonical + '"/>' +
    '<link rel="alternate" type="text/markdown" href="' + canonical + '/llms.txt"/></head><body></body></html>', {headers:{'content-type':'text/html'}});
  if (url === canonical + '/llms.txt') return new Response(scene.markdown.document, {headers:{'content-type':'text/markdown'}});
 }
'''


def model_document(model, pricing):
    document = (f'# Model\n\n## Overview\n\n- **Endpoint**: `https://fal.run/{model}`\n- **Model ID**: `{model}`\n'
                f'\n## Pricing\n\n{pricing}\n\nFor more details, see [fal.ai pricing](https://fal.ai/pricing).\n'
                '\n## API Information\n\nDocumentation and examples.\n')
    if model == workflow.NANO:
        document += ("\n### Input Schema\n\n- **`thinking_level`** (`Enum`, _optional_):\n"
                     "  Controls thinking effort. Omit to use the provider default ('minimal'); thinking cannot be disabled.\n")
    return document


class MarkdownReceiptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name)
        self.receipts = self.job / 'pricing-receipts'
        self.receipts.mkdir()
        self.retrieved = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)

    def verify(self, model=workflow.H3, *, body=None, account_base=None, public_base=None, effective=None, url=None, gate='facade', api_fields=None, page=None):
        video = model == workflow.H3
        account_base = account_base or ('0.0375' if video else '0.08')
        public_base = public_base or ('0.05' if video else '0.08')
        effective = effective or ('0.08' if video else '0.12')
        unit = 'seconds' if video else 'image'
        units = 6 if video else 1
        estimate = str(Decimal(effective) * units)
        config_path = self.job / 'config.json'
        config_path.write_bytes(encoded(dict(model=model)))
        config_sha = sha_file(config_path)
        uid = str(uuid4())
        timestamp = self.retrieved.isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        expires = (self.retrieved + timedelta(minutes=15)).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        api = dict(endpoint_id=model, currency='USD', unit=unit, unit_price=account_base, **(api_fields or {}))
        api_selected = dict(endpoint_id=model, currency='USD', unit=unit, unit_price_usd=account_base)
        selected = dict(base_unit_price_usd=public_base, resolution='768P' if video else '2K')
        selected.update(dict(effective_unit_price_usd=effective) if video else dict(resolution_multiplier=1.5))
        body = model_document(model, H3_PRICING if video else NANO_PRICING) if body is None else body
        sources = []
        for suffix, source_url, payload, selection in [
            ('api', 'https://api.fal.ai/v1/models/pricing?' + urlencode(dict(endpoint_id=model)), encoded(dict(prices=[api], **(page or {}))), api_selected),
            ('public', url or f'https://fal.ai/models/{model}/llms.txt', body if isinstance(body, bytes) else body.encode('utf-8'), selected),
        ]:
            archive = self.receipts / f'{uid}.{suffix}.body'
            archive.write_bytes(payload)
            sources.append(dict(source_url=source_url, retrieved_at=timestamp, body_sha256=sha_file(archive),
                                archive_file=archive.name, selected=selection))
        receipt = dict(schema_version=3, receipt_id=uid, config_sha256=config_sha, model=model, retrieved_at=timestamp,
                       expires_at=expires, currency='USD', api_unit=unit, base_unit_price_usd=account_base,
                       effective_unit_price_usd=effective, resolution_multiplier=None if video else 1.5,
                       estimated_cost_usd=estimate, estimated_cost_usd_decimal=estimate, reserved_units=units,
                       input_duration_seconds=5 if video else None, driving_video_sha256=None, sources=sources,
                       planning_basis='configured_duration+1_reserved_output_second' if video else 'configured_output_count')
        receipt_path = self.receipts / f'{int(self.retrieved.timestamp()*1000):016d}-{uid}.receipt.json'
        receipt_path.write_bytes(encoded(receipt))
        quote = dict(receipt_path=str(receipt_path), receipt_sha256=sha_file(receipt_path), config_sha256=config_sha,
                     config_file_sha256=config_sha, estimated_cost_usd_decimal=estimate)
        with patch.object(workflow if gate == 'facade' else bridge, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = self.retrieved
            if gate == 'bridge':
                context = dict(job_dir=self.job, config=dict(model=model, max_cost_usd=1))
                bridge._receipt(context, dict(quote_sha256=quote['receipt_sha256'], config_sha256=config_sha, amount_usd=estimate))
                return estimate
            return workflow._quote(self.job, dict(quote=quote))['estimated_cost_usd_decimal']

    def test_archived_public_price_selects_actual_2k_nano_and_768p_h3(self):
        self.assertEqual(self.verify(workflow.NANO), '0.12')
        self.assertEqual(self.verify(), '0.48')

    def test_invalid_utf8_archive_is_an_invalid_receipt(self):
        with self.assertRaisesRegex(WorkflowError, 'PRICE_RECEIPT_INVALID'):
            self.verify(body=b'\xff')

    def test_h3_requires_standard_to_be_active_on_receipt_utc_date(self):
        self.retrieved = datetime(2026, 11, 15, 23, 59, 59, tzinfo=timezone.utc)
        with self.assertRaisesRegex(WorkflowError, 'PRICE_RECEIPT_INVALID'):
            self.verify()
        self.retrieved += timedelta(seconds=1)
        self.assertEqual(self.verify(), '0.48')

    def test_h3_archive_must_prove_both_public_rates_and_the_endpoint(self):
        valid = model_document(workflow.H3, H3_PRICING)
        for name, kwargs in {
            'orphan claimed rates': dict(body=model_document(workflow.H3, 'Unknown rates.')),
            'wrong public base': dict(public_base='0.0375'),
            'wrong 768p rate and total': dict(effective='0.0375'),
            'generic rate above published base': dict(account_base='0.06'),
            'duplicate section': dict(body=valid + '\n## Pricing\n' + H3_STANDARD),
            'duplicate current standard': dict(body=valid.replace(H3_STANDARD, H3_STANDARD + ' ' + H3_STANDARD)),
            'undeclared billing basis': dict(body=valid.replace('Billing is calculated per second of video generated. ', '')),
            'wrong model identity': dict(body=valid.replace(f'`{workflow.H3}`', '`another/model`')),
            'wrong endpoint identity': dict(body=valid.replace('https://fal.run/', 'https://unrelated.invalid/')),
            'foreign source': dict(url='https://unrelated.invalid/models/' + workflow.H3 + '/llms.txt'),
            'uncertain surcharge': dict(body=valid.replace(H3_STANDARD, H3_STANDARD + ' Every generation adds $1.')),
            'overlap with active promotion': dict(body=valid.replace('November 15', 'November 25')),
            'account mismatch on legacy HTML': dict(url='https://fal.ai/models/' + workflow.H3, body='<p>legacy</p>'),
        }.items():
            with self.subTest(name=name), self.assertRaisesRegex(WorkflowError, 'PRICE_RECEIPT_INVALID'):
                self.verify(**kwargs)

    def test_nano_markdown_rejects_amount_and_multiplier_without_matching_bytes(self):
        valid = model_document(workflow.NANO, NANO_PRICING)
        for text in [valid.replace('$0.08', '$0.09'), valid.replace('**1.5**', '**2**'),
                     valid.replace('Your request', 'Every image adds $1. Your request')]:
            with self.subTest(text=text), self.assertRaisesRegex(WorkflowError, 'PRICE_RECEIPT_INVALID'):
                self.verify(workflow.NANO, body=text)

    def test_nano_high_thinking_fee_requires_proof_of_the_omitted_input_default(self):
        valid = model_document(workflow.NANO, NANO_PRICING)
        for text in (valid.replace("('minimal')", "('high')"), valid.replace('`thinking_level`', '`other_field`'),
                     valid.replace('### Input Schema', '### Example Output'),
                     valid.replace('- **`thinking_level`', '```md\n- **`thinking_level`') + '\n```\n'):
            with self.subTest(text=text), self.assertRaisesRegex(WorkflowError, 'PRICE_RECEIPT_INVALID'):
                self.verify(workflow.NANO, body=text)

    def test_before_submit_reopens_archived_prices_and_independent_contradictions(self):
        video = model_document(workflow.H3, H3_PRICING)
        nano = model_document(workflow.NANO, NANO_PRICING)
        cases = [(workflow.H3, dict(public_base='0.0375')), (workflow.H3, dict(effective='0.056')),
                 (workflow.H3, dict(account_base='0.06')),
                 (workflow.H3, dict(api_fields={'surcharge_usd':'0.20'})),
                 (workflow.H3, dict(page={'has_more':True,'next_cursor':'next'})),
                 (workflow.H3, dict(api_fields={'resolution_multipliers':{'768P':'4'}})),
                 (workflow.NANO, dict(api_fields={'resolution_multipliers':{'2K':'1.5', 'other':'12'}})),
                 (workflow.NANO, dict(api_fields={'resolution_multipliers':{'1K':'1'}})),
                 (workflow.H3, dict(body=video + '\n### Pricing\nAdditional 768p fees apply.')),
                 (workflow.H3, dict(body=video.replace('## Pricing', '  - **Model ID**: `another/model`\n\n## Pricing'))),
                 (workflow.NANO, dict(body=nano.replace('thinking cannot be disabled.', 'thinking cannot be disabled.\n  - Default: `"high"`')))]
        for gate in ('bridge', 'facade'):
            for model, changes in cases:
                with self.subTest(gate=gate, model=model, case=str(changes)[:90]), self.assertRaisesRegex(WorkflowError, 'PRICE_RECEIPT_INVALID'):
                    self.verify(model, gate=gate, **changes)


class PrequoteRecoveryTests(unittest.TestCase):
    def test_same_manifest_requotes_before_first_submit_and_resumes_one_id(self):
        from test_sheet_video import FFMPEG
        for strategy in ('sheet', 'video'):
            with self.subTest(strategy=strategy):
                fixture = fixtures.ManagedWorkflowTests()
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                options = dict(fixture.options, strategy=strategy)
                if strategy == 'video':
                    options.update(ffmpeg_exe=str(FFMPEG), subject=fixtures.WALK_SUBJECT)
                commands = []
                def unavailable(command, job):
                    commands.append(command)
                    return dict(state='BLOCKED', block_reason='PRICE_NOT_VERIFIABLE', retry_safe=False)
                blocked = workflow.generate(options, transport=unavailable)
                self.assertEqual((blocked['state'], blocked['block_reason']), ('BLOCKED', 'PRICE_NOT_VERIFIABLE'), blocked)
                self.assertEqual(commands, ['pricing'])
                self.assertEqual(fixture.state()['operations'], {})
                attempt = fixture.read(blocked)['attempts'][0]
                self.assertIsNone(attempt['jobs']['primary']['request_id'])
                fixture.scene['pending'] = True
                model = workflow.H3 if strategy == 'video' else workflow.NANO
                fixture.scene['markdown'] = dict(model=model, document=model_document(model, H3_PRICING if strategy == 'video' else NANO_PRICING),
                                                  unit='seconds' if strategy == 'video' else 'image', base='0.0375' if strategy == 'video' else '0.08')
                network = fixtures.NETWORK.replace(" if(url.startsWith('https://api.fal.ai/", MARKDOWN_FETCH + " if(url.startsWith('https://api.fal.ai/", 1)
                with patch.object(fixtures, 'NETWORK', network):
                    for _ in range(2):
                        resumed = workflow.resume(blocked['run_manifest'], transport=fixture.transport, poll_seconds=0)
                        self.assertEqual(resumed['state'], 'PENDING', resumed)
                        attempts = fixture.read(resumed)['attempts']
                        self.assertEqual([a['attempt_id'] for a in attempts], [attempt['attempt_id']])
                        self.assertEqual(len(fixture.posts()), 1)
                self.assertEqual(len({op['provider_request_id'] for op in fixture.state()['operations'].values()
                                      if op.get('provider_request_id')}), 1)


if __name__ == '__main__':
    unittest.main()
