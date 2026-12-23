from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cpi_calendar import check, parse_releases, publication_due


class CpiCalendarTests(unittest.TestCase):
    def test_calendar_wait_and_retry(self):
        raw = (
            'BEGIN:VEVENT\r\nSUMMARY:Consumer Price Index\r\nDTSTART;TZID=US-Eastern:20261210T083000\r\nEND:VEVENT\r\n'
            'BEGIN:VEVENT\r\nSUMMARY:Consumer Price Index\r\nDTSTART;TZID=US-Eastern:20270113T083000\r\nEND:VEVENT\r\n'
        )
        releases = parse_releases(raw)
        at = datetime(2026, 12, 10, 13, 30, tzinfo=timezone.utc)
        self.assertIsNone(check('2026-10', at.replace(minute=29,second=59), releases))
        self.assertEqual(check('2026-10', at, releases), ('2026-11', at))
        self.assertEqual(check('2026-10', at.replace(minute=31), releases), ('2026-11', at))
        self.assertEqual(check('2026-10', at.replace(hour=16), releases), ('2026-11', at))
        self.assertIsNone(check('2026-11', at.replace(hour=16), releases))

    def test_stale_calendar_uses_bls_publication(self):
        now = datetime(2027, 1, 15, 15, tzinfo=timezone.utc)
        self.assertEqual(check('2026-11', now, [], lambda: '2026-12'), ('2026-12', None))
        self.assertIsNone(check('2026-12', now, [], lambda: '2026-12'))

    def test_retry_publication_when_repository_is_ahead(self):
        now = datetime(2026, 12, 10, 15, tzinfo=timezone.utc)
        download = lambda url: b'{"data_through":"2026-10"}'
        self.assertTrue(publication_due('2026-11', now, download))
        self.assertFalse(publication_due('2026-10', now, download))
