from pathlib import Path
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package_site import DATA_FILES, PUBLIC_FILES, HTML_FILE, HEADLINE_COLUMNS, HEADLINE_SLOT, package_site


class PackageTests(unittest.TestCase):
    def test_first_view_tracks_uploaded_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            root, output = Path(folder), Path(folder) / 'site'
            for name in PUBLIC_FILES:
                (root / name).write_bytes(b'')
            (root / HTML_FILE).write_text(HEADLINE_SLOT, encoding='utf8')
            versions = []
            for value in ('0.125', '0.150'):
                row = ['2024-07', value, '', '0', '</script>']
                (root / 'ism_data.csv').write_text(','.join(HEADLINE_COLUMNS) + '\n' + ','.join(row), encoding='utf8')
                versions.append(package_site(root, output)['version'])
                page = (output / 'index.html').read_text(encoding='utf8')
                self.assertEqual(page, (output / HTML_FILE).read_text(encoding='utf8'))
                self.assertEqual(page.count('</script>'), 1)
                payload = json.loads(page.split('>', 1)[1].split('</script>')[0])
                self.assertEqual(payload, {'version': versions[-1], 'rows': [row]})
            self.assertNotEqual(*versions)

    def test_snapshot_paths_change_with_uploads_and_preserve_original_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root, output = Path(folder) / 'source', Path(folder) / 'site'
            root.mkdir()
            for name in PUBLIC_FILES:
                (root / name).write_bytes(('original:' + name).encode())
            first = package_site(root, output)
            for name in DATA_FILES:
                self.assertEqual((output / first['files'][name]).read_bytes(), (root / name).read_bytes())
            self.assertEqual((output / 'index.html').read_bytes(), (root / HTML_FILE).read_bytes())
            self.assertEqual(package_site(root, output)['version'], first['version'])
            changed = DATA_FILES[0]
            (root / changed).write_bytes(b'new uploaded data')
            second = package_site(root, output)
            self.assertNotEqual(first['version'], second['version'])
            self.assertNotEqual(first['files'][changed], second['files'][changed])
            self.assertEqual((output / first['files'][changed]).read_bytes(), ('original:' + changed).encode())
            self.assertEqual((output / second['files'][changed]).read_bytes(), b'new uploaded data')
            published = (output / 'data-manifest.json').read_bytes()
            (root / DATA_FILES[-1]).unlink()
            with self.assertRaises(FileNotFoundError):
                package_site(root, output)
            self.assertEqual((output / 'data-manifest.json').read_bytes(), published)
            self.assertEqual(json.loads(published)['version'], second['version'])


if __name__ == '__main__':
    unittest.main()
