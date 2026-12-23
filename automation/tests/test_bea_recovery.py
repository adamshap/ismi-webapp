import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'automation'))
import bea_publication as publication
import update


class PublicationTests(unittest.TestCase):
    def setUp(self):
        version = 'a' * 64
        self.path = f'data/{version}/data-update.json'
        self.manifest = {'version': version, 'files': {'data-update.json': self.path}}
        self.state = {'latest_month': '2026-11'}
        self.marker = {'data_through': '2026-11'}

    def check(self, *responses):
        self.read = Mock(side_effect=responses)
        files = {ROOT / 'automation/state.json': self.state, ROOT / 'data-update.json': self.marker}
        with patch.object(Path, 'read_bytes', lambda path: json.dumps(files[path]).encode()):
            return publication.publication_due(ROOT, self.read)

    def test_committed_release_missing_after_deployment_failure(self):
        self.assertTrue(self.check(self.manifest, {'data_through': '2026-10'}))
        self.assertTrue(self.read.call_args_list[0].args[0].startswith(
            publication.SITE + 'data-manifest.json?check='))
        self.assertEqual(self.read.call_args_list[1], call(publication.SITE + self.path))

    def test_current_or_newer_live_release_is_left_alone(self):
        for month in ('2026-11', '2026-12'):
            self.assertFalse(self.check(self.manifest, {'data_through': month}))

    def test_missing_snapshot_recovers_but_transient_errors_do_not_redeploy(self):
        missing = HTTPError(publication.SITE, 404, 'missing', {}, None)
        self.assertTrue(self.check(missing))
        self.assertTrue(self.check(self.manifest, missing))
        self.assertFalse(self.check(HTTPError(publication.SITE, 503, 'busy', {}, None)))
        self.assertFalse(self.check(self.manifest, TimeoutError()))

    def test_invalid_and_inconsistent_markers_are_not_published(self):
        self.assertFalse(self.check(self.manifest, {'data_through': '2026-00'}))
        self.manifest['files']['data-update.json'] = 'data-update.json'
        self.assertFalse(self.check(self.manifest))
        self.assertEqual(self.read.call_count, 1)
        self.marker['data_through'] = '2026-10'
        with self.assertRaises(ValueError):
            self.check()
        self.read.assert_not_called()


class RetryTests(unittest.TestCase):
    def setUp(self):
        self.args = SimpleNamespace(root=ROOT, mode='update', full_history=False, cached_inputs=None,
                                    output=None, expected_month='2026-11', release_utc='2026-12-23T13:30:00Z')
        self.waiting = dict(status='waiting_for_release', changed=False, data_changed=False)
        self.run_update = self.enterContext(patch.object(update, 'run'))
        self.sleep = self.enterContext(patch.object(update.time, 'sleep'))

    def test_reprobe_same_release_and_stop_as_soon_as_available(self):
        ready = dict(status='updated', changed=True, data_changed=True)
        self.run_update.side_effect = [self.waiting, ready]
        self.assertIs(update.run_with_retries(self.args), ready)
        self.sleep.assert_called_once_with(60)
        self.assertEqual(self.run_update.call_args_list, [
            call(ROOT, 'update', False, None, None, self.args.expected_month, self.args.release_utc)
        ] * 2)

    def test_persistent_lag_exits_without_changes(self):
        self.run_update.return_value = self.waiting
        self.assertEqual(update.run_with_retries(self.args), self.waiting)
        self.assertEqual(self.run_update.call_count, 4)
        self.assertEqual(self.sleep.call_args_list, [call(60), call(120), call(180)])

    def test_no_retries_for_manual_validation_or_unscheduled_updates(self):
        self.run_update.return_value = self.waiting
        for mode, month in [('validate', '2026-11'), ('benchmark', '2026-11'), ('update', None)]:
            self.args.mode, self.args.expected_month = mode, month
            self.assertIs(update.run_with_retries(self.args), self.waiting)
        self.sleep.assert_not_called()
        self.assertEqual(self.run_update.call_count, 3)

    def test_validation_failures_propagate_immediately(self):
        self.run_update.side_effect = ValueError('inconsistent release')
        with self.assertRaisesRegex(ValueError, 'inconsistent release'):
            update.run_with_retries(self.args)
        self.run_update.assert_called_once()
        self.sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
