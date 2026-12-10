"""Populate the CPI goods and services history without changing other series."""
import argparse
import json
from pathlib import Path

import pandas as pd

import cpi_sectors
from cpi_ismi import ROOT, read_prices


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bulk-directory', type=Path)
    parser.add_argument('--preview', type=Path, help='Compare the backfill with the approved baseline preview')
    args = parser.parse_args()
    path = ROOT / 'cpi-ismi.json'
    snapshot = json.loads(path.read_bytes())
    config = json.loads((ROOT / 'automation/cpi_sector_baskets.json').read_bytes())
    last = pd.Period(snapshot['data_through'], freq='M')
    months = pd.period_range(config['eras'][0]['from'], last, freq='M')
    prices = read_prices(cpi_sectors.series_ids(config), last, args.bulk_directory,
                         skip_recent=(cpi_sectors.HOUSEHOLD['operations'],))
    calculated = cpi_sectors.calculate(prices, config, months)
    if args.preview:
        preview = pd.read_csv(args.preview).set_index('date')
        result = pd.DataFrame(calculated).set_index('date').loc[preview.index]
        for group in ('goods', 'services'):
            a, b = result[f'ismi_fine_{group}_ar1_k3'], preview[f'{group}_ismi']
            if not a.isna().equals(b.isna()) or abs(a-b).max() > 1.01e-8:
                raise ValueError(f'The approved CPI {group} preview did not reproduce')
    for source, new in zip(snapshot['rows'], calculated, strict=True):
        assert source['date'] == new['date']
        source.update(new)
    for group in ('goods', 'services'):
        snapshot['basket_change'][group] = [
            sum(item['group'] == group for item in era['categories']) for era in config['eras']
        ]
        key = f'ismi_fine_{group}_ar1_k3'
        assert calculated[0][key] is not None and calculated[-1][key] is not None
        print(f'{group.title()} CPI ISMI through {last}: {calculated[-1][key]:+.6f}.')
    path.write_text(json.dumps(snapshot, separators=(',', ':'), allow_nan=False) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
