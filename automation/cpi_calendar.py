"""Check the BLS CPI calendar without downloading the component histories."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
import urllib.request
from http.client import IncompleteRead
import time
from zoneinfo import ZoneInfo

CALENDAR = 'https://www.bls.gov/schedule/news_release/bls.ics'
MIRROR = 'https://blsmon1.bls.gov/schedule/news_release/bls.ics'
EASTERN = ZoneInfo('America/New_York')
API = 'https://api.bls.gov/publicAPI/v2/timeseries/data/'
PUBLISHED_SNAPSHOT = 'https://adamshap.github.io/ismi-webapp/cpi-ismi.json'


def fetch(url, payload=None):
    request = urllib.request.Request(
        url, data=None if payload is None else json.dumps(payload).encode('utf8'),
        headers={'User-Agent': 'Mozilla/5.0 (ISMI dashboard; public BLS data)',
                 'Content-Type': 'application/json'})
    # The BLS API POST is a read-only data query. Never send its key to a mirror.
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except (OSError, IncompleteRead) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (408, 429, 500, 502, 503, 504):
                raise
            if attempt == 2:
                raise
            if attempt == 1 and payload is None and url.startswith('https://downloadt.bls.gov/'):
                request = urllib.request.Request(url.replace('https://downloadt.bls.gov/', 'https://download.bls.gov/', 1),
                                                 headers=request.headers)
            time.sleep(2 ** attempt)


def parse_releases(text):
    releases = []
    for event in re.findall(r'BEGIN:VEVENT\s+(.*?)END:VEVENT', text, flags=re.S):
        if not re.search(r'^SUMMARY:Consumer Price Index\s*$', event, re.M) or 'STATUS:CANCELLED' in event:
            continue
        start = re.search(r'^DTSTART([^:\r\n]*):(\d{8}T\d{6})(Z?)\s*$', event, re.M)
        if not start:
            raise ValueError('BLS CPI event lacks a usable timestamp')
        when = datetime.strptime(start[2], '%Y%m%dT%H%M%S')
        if start[3]:
            when = when.replace(tzinfo=timezone.utc).astimezone(EASTERN)
        else:
            if start[1] not in (';TZID=US-Eastern', ';TZID=America/New_York'):
                raise ValueError(f'Unrecognized BLS calendar timezone {start[1]}')
            when = when.replace(tzinfo=EASTERN)
        reference = (when.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
        releases.append((reference, when.astimezone(timezone.utc)))
    if not releases:
        raise ValueError('BLS calendar contains no CPI releases')
    return sorted(set(releases), key=lambda row: row[1])


def published_month():
    raw = json.loads(fetch(API + 'CUUR0000SA0'))
    if raw['status'] != 'REQUEST_SUCCEEDED':
        raise ValueError('BLS did not confirm the latest CPI publication')
    return max(row['year'] + '-' + row['period'][1:]
               for row in raw['Results']['series'][0]['data']
               if re.fullmatch(r'M(0[1-9]|1[0-2])', row['period'])
               and re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', row['value']) and float(row['value']) > 0)


def check(latest, now, releases, probe=published_month):
    due = max((row for row in releases if row[1] + timedelta(minutes=1) <= now), default=None)
    if due and due[0] > latest and any(when > now for _, when in releases):
        return due
    # Confirm the actual reference month with the official series if the
    # calendar rolled over, is unavailable, or the final listed release is due.
    if not any(when > now for _, when in releases):
        month = probe()
        if month > latest:
            return month, due[1] if due and due[0] == month else None
    return None


def publication_due(latest, now, download=fetch):
    try:
        url = f'{PUBLISHED_SNAPSHOT}?check={int(now.timestamp())}'
        live_month = json.loads(download(url))['data_through']
        return live_month < latest
    except HTTPError as error:
        if error.code == 404:
            return True
        print(f'Could not check the deployed CPI snapshot: {error}')
    except (OSError, KeyError, ValueError) as error:
        print(f'Could not check the deployed CPI snapshot: {error}')
    return False


def main():
    root = Path(__file__).resolve().parents[1]
    latest = json.loads((root / 'cpi-ismi.json').read_bytes())['data_through']
    releases = []
    for url in (CALENDAR, MIRROR):
        try:
            releases = parse_releases(fetch(url).decode('utf-8-sig'))
            break
        except (OSError, ValueError) as error:
            print(f'CPI calendar unavailable at {url}: {error}')
    now = datetime.now(timezone.utc)
    result = check(latest, now, releases)
    month, when = result or ('', None)
    release_utc = when.isoformat() if when else ''
    print(f'CPI data through {latest}. ' + (f'Update due for {month}.' if month else 'No update due.'))
    republish = not month and publication_due(latest, now)
    if republish:
        print('The live site is missing the committed CPI snapshot; retrying publication.')
    if output := os.environ.get('GITHUB_OUTPUT'):
        with open(output, 'a', encoding='utf8') as file:
            file.write(f'expected_month={month}\nrelease_utc={release_utc}\nrepublish={str(republish).lower()}\n')


if __name__ == '__main__':
    main()
