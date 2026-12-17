import sys
from io import BytesIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch
from openpyxl import Workbook
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bea_workbook import tables, read_book


def workbook(mixed=False):
    book = Workbook()
    for i, name in enumerate(['U20404', 'U20405']):
        sheet = book.create_sheet(name + '-M')
        sheet['A5'] = 'Data published ' + ('February' if mixed and i else 'January')
        sheet['D8'] = '2026M01'
        sheet['A9'], sheet['C9'], sheet['D9'] = 1, 'CODE', 20+i
    content = BytesIO()
    book.save(content)
    return content.getvalue()


class BackupTests(TestCase):
    @patch('bea_workbook.download')
    def test_whole_release_after_partial_api_failure(self, download):
        client = Mock()
        client.table.side_effect = [999, RuntimeError('timeout')]
        download.return_value = workbook()
        first, second = tables(client, ('U20404', 'U20405'), '2026')
        self.assertEqual([first.CODE.iloc[0], second.CODE.iloc[0]], [20, 21])
        self.assertEqual(download.call_count, 1)

    def test_rejects_mixed_or_incomplete_history(self):
        for mixed, years in [(True, '2026'), (False, 'ALL')]:
            with self.assertRaises(ValueError):
                read_book(workbook(mixed), ('U20404', 'U20405'), years)

    @patch('bea_workbook.time.sleep')
    @patch('bea_workbook.urlopen', side_effect=[TimeoutError(), BytesIO(b'complete')])
    def test_retry(self, opened, sleep):
        from bea_workbook import download
        self.assertEqual(download(), b'complete')
        self.assertEqual(opened.call_count, 2)
