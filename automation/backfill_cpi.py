"""Reproduce the approved pre-May-2018 CPI ISMI backfill."""
import argparse
import csv
import json
from pathlib import Path

import pandas as pd

from cpi_ismi import ROOT, calculate, read_prices, series_ids

START = '2010-01'
END = '2018-04'
CHANGE = '2018-05'


def historical_basket(path):
    categories, december = {}, {}
    with path.open(encoding='utf8', newline='') as file:
        for row in csv.DictReader(file):
            code = row['component_code']
            categories[code] = {
                'code': code, 'parent': code, 'name': row['component'],
                'core': row['core'] == 'True',
                'seasonally_adjusted': row['bls_seasonally_adjusted'] == 'True',
            }
            december.setdefault(row['december_weight_year'], {})[code] = float(row['december_weight'])
    assert len(categories) == 104 and sum(row['core'] for row in categories.values()) == 52
    assert all(set(row) == set(categories) for row in december.values())
    return {'categories': list(categories.values()), 'december_weights': december}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bulk-directory', type=Path)
    parser.add_argument('--preview', type=Path, help='Check the default series against the approved preview')
    args = parser.parse_args()
    snapshot = ROOT / 'cpi-ismi.json'
    current = json.loads(snapshot.read_bytes())
    live_rows = [row for row in current['rows'] if row['date'] >= CHANGE]
    assert live_rows[0]['date'] == CHANGE and live_rows[-1]['date'] == current['data_through']
    config = historical_basket(ROOT / 'automation/cpi_history_weights.csv')
    end = pd.Period(END, freq='M')
    prices = read_prices(series_ids(config), end, args.bulk_directory)
    history = calculate(prices, config, pd.period_range(START, END, freq='M'))
    assert len(history) == 100
    for group in ('headline', 'core'):
        key = f'ismi_fine_{group}_ar1_k3'
        assert all(row[group + '_coverage'] >= .99 and row[key] is not None for row in history)
        if args.preview:
            approved = pd.read_csv(args.preview).set_index('date')
            delta = max(abs(row[key] - approved.at[row['date'], group + '_ismi']) for row in history)
            if delta > 1.01e-8:
                raise ValueError(f'{group} differs from the approved preview by {delta:.8g}')
        print(f'{group.title()} CPI: {len(history)} months from {history[0]["date"]} to {history[-1]["date"]}')
    current['basket_change'] = {'date': CHANGE, 'headline': [104, 114], 'core': [52, 54]}
    current['rows'] = history + live_rows
    snapshot.write_text(json.dumps(current, separators=(',', ':'), allow_nan=False) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
