"""Read all requested tables from one official monthly workbook during API outages."""
from io import BytesIO
from http.client import IncompleteRead
from urllib.request import urlopen, Request
from urllib.error import HTTPError
import re
import time
from openpyxl import load_workbook

URL = 'https://apps.bea.gov/national/Release/XLS/Underlying/Section2All_xls.xlsx'


def download():
    for attempt in range(3):
        try:
            with urlopen(Request(URL, headers={'User-Agent': 'EconHeatmap/1.0'}), timeout=60) as r:
                return r.read()
        except (OSError, IncompleteRead) as exc:
            if attempt == 2 or isinstance(exc, HTTPError) and exc.code not in (408, 429, 500, 502, 503, 504):
                raise
            time.sleep(2 ** attempt)


def tables(client, names, years):
    if getattr(client, '_workbook_backup', None) is not True:
        try:
            return tuple(client.table(name, years) for name in names)
        except RuntimeError:
            client._workbook_backup = True
            print('BEA API unavailable. Checking the same monthly tables in the BEA workbook.', flush=True)
    # Never combine one table from the API with another from the workbook.
    return read_book(download(), names, years)


def read_book(raw, names, years):
    import pandas as pd
    book = load_workbook(BytesIO(raw), data_only=True, read_only=True)
    frames, stamps = [], set()
    try:
        for name in names:
            rows = book[name + '-M'].iter_rows(values_only=True)
            headers = [next(rows) for _ in range(8)]
            if 'Data published ' not in str(headers[4][0]):
                raise ValueError('Missing BEA publication date')
            columns = [(i, (int(v[:4])-1960)*12 + int(v[-2:])-1)
                       for i, v in enumerate(headers[7]) if isinstance(v, str)
                       and re.fullmatch(r'\d{4}M(?:0[1-9]|1[0-2])', v)
                       and (years == 'ALL' or v[:4] in years.split(','))]
            periods = [month for _, month in columns]
            if not periods or periods != list(range(periods[0], periods[-1]+1)) or years == 'ALL' and periods[0] != -12:
                raise ValueError('Incomplete BEA monthly date grid')
            stamps.add((headers[4][0], periods[0], periods[-1]))
            values = {}
            for row in rows:
                if not str(row[0]).isdigit() or not row[2]:
                    continue
                code = str(row[2]).strip()
                series = [row[i] if isinstance(row[i], (int, float)) else None for i, _ in columns]
                if code in values and values[code] != series:
                    raise ValueError('Conflicting BEA workbook observations')
                values[code] = series
            frames.append(pd.DataFrame(values, index=periods, dtype=float))
        if len(stamps) != 1:
            raise ValueError('BEA workbook has inconsistent publication dates')
        return tuple(frames)
    finally:
        book.close()
