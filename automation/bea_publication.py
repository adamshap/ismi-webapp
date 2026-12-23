"""Check the live BEA snapshot without loading calculation dependencies."""
import json
import os
from pathlib import Path
import re
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
SITE = 'https://adamshap.github.io/ismi-webapp/'


def read_json(url):
    with urlopen(url, timeout=15) as response:
        return json.load(response)


def valid_month(value):
    return isinstance(value, str) and re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', value)


def publication_due(root, read=read_json):
    latest = json.loads((root / 'automation/state.json').read_bytes())['latest_month']
    committed = json.loads((root / 'data-update.json').read_bytes())['data_through']
    if not valid_month(latest) or latest != committed:
        raise ValueError('Committed BEA state and release metadata must agree')

    try:
        # Follow the manifest used by visitors, including its immutable snapshot path.
        manifest = read(f'{SITE}data-manifest.json?check={time.time_ns()}')
        version = manifest['version']
        if not re.fullmatch(r'[0-9a-f]{64}', version):
            raise ValueError('Invalid release version')
        path = f'data/{version}/data-update.json'
        if manifest['files']['data-update.json'] != path:
            raise ValueError('Invalid release path')
        live = read(SITE + path)['data_through']
        if not valid_month(live):
            raise ValueError('Invalid live BEA month')
    except HTTPError as error:
        if error.code == 404:
            print('BEA release missing from Pages. Retrying publication.')
            return True
        print(f'::warning::BEA publication check returned HTTP {error.code}. Retry next check.')
        return False
    except (OSError, HTTPException, KeyError, TypeError, ValueError) as error:
        print(f'::warning::Cannot verify live BEA release ({type(error).__name__}). Retry next check.')
        return False
    print(f'BEA data through {committed} on main and {live} on Pages.')
    return live < committed


if __name__ == '__main__':
    due = publication_due(ROOT)
    if output := os.environ.get('GITHUB_OUTPUT'):
        with open(output, 'a', encoding='utf-8') as stream:
            print(f'republish={str(due).lower()}', file=stream)
