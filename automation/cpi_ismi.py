"""Update the dashboard's fixed, non-overlapping BLS CPI-U ISMI basket."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import argparse
from datetime import datetime, timezone
import json
import os
import re

import numpy as np
import pandas as pd

from cpi_calendar import API, fetch

ROOT = Path(__file__).resolve().parents[1]
BULK = 'https://downloadt.bls.gov/pub/time.series/cu/cu.'
PARTS = ('0.Current', '1.AllItems', '2.Summaries', '11.USFoodBeverage', '12.USHousing',
         '13.USApparel', '14.USTransportation', '15.USMedical', '16.USRecreation',
         '17.USEducationAndCommunication', '18.USOtherGoodsAndServices', '20.USCommoditiesServicesSpecial')
HEADLINE, CORE = 'CUUR0000SA0', 'CUUR0000SA0L1E'
SETTINGS = (1, 3, 12)
RUNS = (2, 3, 4)
VALID_MONTH = r'M(0[1-9]|1[0-2])'


def series_ids(config):
    categories = config['categories']
    nsa = ['CUUR0000' + item['code'] for item in categories]
    sa = ['CUSR0000' + item['code'] for item in categories if item['seasonally_adjusted']]
    return [*nsa, *sa, HEADLINE, CORE]


def read_prices(ids, through, bulk_directory=None, skip_recent=()):
    def read(part):
        raw = (bulk_directory / part).read_bytes() if bulk_directory else fetch(BULK + 'data.' + part)
        f = pd.read_csv(BytesIO(raw), sep='\t', dtype=str)
        f.columns = f.columns.str.strip()
        sid, month = f.series_id.str.strip(), f.period.str.strip()
        keep = sid.isin(ids) & month.str.fullmatch(VALID_MONTH)
        return pd.DataFrame({'sid': sid[keep], 'date': f.year[keep].str.strip() + '-' + month[keep].str[1:],
                             'value': pd.to_numeric(f.value[keep], errors='coerce')})
    parts = [part for part in PARTS if not bulk_directory or (bulk_directory / part).exists()]
    with ThreadPoolExecutor(max_workers=5) as pool:
        frames = list(pool.map(read, parts))
    prices = pd.concat(frames).groupby(['date', 'sid']).value
    count = prices.nunique()
    if (count > 1).any():
        raise ValueError('BLS bulk files disagree on CPI values; retry when their release snapshots match')
    prices = prices.first().unstack().reindex(columns=ids)
    prices.index = pd.PeriodIndex(prices.index, freq='M')
    prices = prices.reindex(pd.period_range('1998-01', through, freq='M'))
    missing = [sid for sid in prices.columns[prices.loc[through].isna()] if sid not in skip_recent]
    if not bulk_directory:
        for start in range(0, len(missing), 25):
            batch = missing[start:start + 25]
            payload = {'seriesid': batch, 'startyear': str(through.year - 1), 'endyear': str(through.year)}
            if registration_key := os.environ.get('BLS_API_KEY'):
                payload['registrationkey'] = registration_key
            result = json.loads(fetch(API, payload))
            if result['status'] != 'REQUEST_SUCCEEDED':
                raise ValueError('BLS CPI component API is temporarily unavailable; retry next scheduled run')
            for entry in result['Results']['series']:
                for row in entry['data']:
                    if not re.fullmatch(VALID_MONTH, row['period']):
                        continue
                    t = pd.Period(row['year'] + '-' + row['period'][1:], freq='M')
                    value = pd.to_numeric(row['value'], errors='coerce')
                    if t in prices.index and entry['seriesID'] in batch and pd.notna(value):
                        prices.at[t, entry['seriesID']] = value
    prices = prices.where(prices > 0)
    if prices.loc[through, [HEADLINE, CORE]].isna().any():
        raise ValueError(f'BLS headline and core CPI are not yet available for {through}')
    return prices


def get_annual(ref_year, config):
    if str(ref_year) in config['december_weights']:
        return config['december_weights'][str(ref_year)]
    raw = pd.read_csv(BytesIO(fetch(BULK + 'aspect')), dtype=str, sep='\t')
    raw.columns = raw.columns.str.strip()
    f = raw[['series_id', 'year', 'period', 'aspect_type', 'value']].apply(lambda col: col.str.strip())
    codes = {c[field] for c in config['categories'] for field in ('code', 'parent')}
    wanted = f.loc[(f.year == str(ref_year + 1)) & (f.period == 'M01') & (f.aspect_type == 'I1')
                   & f.series_id.isin({'CUUR0000' + code for code in codes})]
    weights = {row.series_id[8:]: float(row.value) for row in wanted.itertuples()}
    if set(weights) != codes:
        raise ValueError(f'BLS December {ref_year} weights are incomplete; waiting for the January CPI metadata')
    return weights


def december_weights(categories, annual):
    weights = pd.Series({item['code']: annual[item['code']] for item in categories})
    parents = {}
    for item in categories:
        parents.setdefault(item['parent'], []).append(item['code'])
    for parent, children in parents.items():
        total, target = weights[children].sum(), annual[parent]
        if total <= 0 or target <= 0 or abs(total - target) > .0005 * (len(children) + 1) + 1e-8:
            raise ValueError(f'BLS weight for {parent} no longer reconciles with its selected categories')
        weights.loc[children] *= target / total
    if abs(weights.sum() - 100) > .02 or not np.isfinite(weights).all() or (weights <= 0).any():
        raise ValueError('BLS weights do not cover the full fixed CPI-U basket')
    return weights


def calculate_momentum(prices, categories, months, groups, weights_for_year, annual_ids):
    codes = [item['code'] for item in categories]
    actual = prices[['CUUR0000' + code for code in codes]].set_axis(codes, axis=1)
    source = prices[[(('CUSR0000' if item['seasonally_adjusted'] else 'CUUR0000') + item['code'])
                     for item in categories]].set_axis(codes, axis=1)
    inflation = np.log(source / source.shift())
    lags = [inflation.shift(n).to_numpy() for n in range(1, 13)]
    seasonal = pd.get_dummies(prices.index.month, drop_first=True).to_numpy(dtype=float)
    values = inflation.to_numpy()
    annuals = {}
    rows = []
    for month in months:
        ref_year = month.year - 1
        ref = pd.Period(f'{ref_year}-12', freq='M')
        if ref_year not in annuals:
            annuals[ref_year] = weights_for_year(ref_year).reindex(codes)
        original = annuals[ref_year]
        w = (original * actual.loc[month - 1] / actual.loc[ref]).to_numpy()
        i = prices.index.get_loc(month)
        window = slice(i - 120, i + 1)
        row = {'date': str(month)}
        for group, sid in annual_ids.items():
            yoy = 100 * (prices.at[month, sid] / prices.at[month - 12, sid] - 1)
            row['cpi_yoy_' + group] = round(float(yoy), 8) if np.isfinite(yoy) else None
        for ar in SETTINGS:
            residuals = np.full((len(codes), 4), np.nan)
            for j, item in enumerate(categories):
                terms = [np.ones(121)]
                if not item['seasonally_adjusted']:
                    terms.extend(seasonal[window].T)
                terms.extend(lag[window, j] for lag in lags[:ar])
                x = np.column_stack(terms)
                y = values[window, j]
                valid = np.isfinite(y) & np.isfinite(x).all(axis=1)
                if valid.sum() >= 100 and np.isfinite(y[-2:]).all() and np.isfinite(x[-2:]).all():
                    fit = np.linalg.lstsq(x[valid], y[valid], rcond=None)[0]
                    residuals[j] = y[-4:] - x[-4:] @ fit
            for k in RUNS:
                run = residuals[:, -k:]
                available = np.isfinite(run).all(axis=1) & np.isfinite(w)
                for group, subset in groups:
                    included = available & subset
                    coverage = original.to_numpy()[included].sum() / original.to_numpy()[subset].sum()
                    if ar == 1 and k == 3:
                        row[f'{group}_coverage'] = round(float(coverage), 8)
                    pos = neg = None
                    if coverage >= .99:
                        shares = w[included] / w[included].sum()
                        pos = float(shares[(run[included] > 0).all(axis=1)].sum())
                        neg = float(shares[(run[included] < 0).all(axis=1)].sum())
                        if min(pos, neg) < 0 or pos + neg > 1 + 1e-12:
                            raise ValueError('Invalid CPI momentum shares')
                    prefix = f'ismi_fine_{group}'
                    for field, value in [('', None if pos is None else pos-neg), ('_positive', pos), ('_negative', neg)]:
                        row[f'{prefix}{field}_ar{ar}_k{k}'] = round(value, 8) if value is not None else None
        rows.append(row)
    return rows


def calculate(prices, config, months):
    categories = config['categories']
    groups = [('headline', np.ones(len(categories), dtype=bool)),
              ('core', np.array([item['core'] for item in categories]))]

    def weights_for_year(year):
        annual = get_annual(year, config)
        result = december_weights(categories, annual)
        config['december_weights'][str(year)] = annual
        return result

    return calculate_momentum(prices, categories, months, groups, weights_for_year,
                              {'headline': HEADLINE, 'core': CORE})


def main():
    import cpi_sectors

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--month', required=True)
    parser.add_argument('--release-utc', default='')
    parser.add_argument('--validate', action='store_true')
    parser.add_argument('--bulk-directory', type=Path)
    args = parser.parse_args()
    path = ROOT / 'cpi-ismi.json'
    basket = ROOT / 'automation/cpi_basket.json'
    sector_basket = ROOT / 'automation/cpi_sector_baskets.json'
    stored = json.loads(path.read_bytes())
    config = json.loads(basket.read_bytes())
    sectors_raw = sector_basket.read_bytes()
    sectors = json.loads(sectors_raw)
    through, latest = pd.Period(args.month, freq='M'), pd.Period(stored['data_through'], freq='M')
    if through < latest or (through == latest and not args.validate):
        print(f'CPI dashboard already covers {stored["data_through"]}.')
        return
    if args.release_utc:
        released = datetime.fromisoformat(args.release_utc)
        if released.tzinfo is None or released > datetime.now(timezone.utc):
            raise ValueError('CPI release date must be timezone-aware and in the past')
    ids = list(dict.fromkeys(series_ids(config) + cpi_sectors.series_ids(sectors)))
    prices = read_prices(ids, through, args.bulk_directory, skip_recent=(cpi_sectors.HOUSEHOLD['operations'],))
    months = pd.period_range(min(through, latest + 1), through, freq='M')
    rows = calculate(prices, config, months)
    for row, sector_row in zip(rows, cpi_sectors.calculate(prices, sectors, months), strict=True):
        assert row['date'] == sector_row['date']
        row.update(sector_row)
    last = rows[-1]
    for group in ('headline', 'core', 'goods', 'services'):
        if last[f'ismi_fine_{group}_ar1_k3'] is None:
            raise ValueError(f'CPI {through} {group} coverage is only {last[group + "_coverage"]:.2%}; will retry')
    print(json.dumps({key: value for key, value in last.items() if key == 'date' or key.endswith(('coverage', 'ar1_k3'))}, indent=2))
    if args.validate:
        if through == latest:
            for group in ('headline', 'core', 'goods', 'services'):
                field = f'ismi_fine_{group}_ar1_k3'
                baseline = stored['rows'][-1][field]
                print(f'{group} saved {baseline:+.8f}, recalculated {last[field]:+.8f}')
                if args.bulk_directory and abs(last[field] - baseline) > .000001:
                    raise ValueError(f'Approved CPI {group} preview did not reproduce')
        return
    updated = {**stored, 'data_through': str(through), 'release_utc': args.release_utc or None,
               'rows': stored['rows'] + rows}
    path.write_text(json.dumps(updated, separators=(',', ':'), allow_nan=False) + '\n', encoding='utf8')
    if str(through.year - 1) not in json.loads(basket.read_bytes())['december_weights']:
        basket.write_text(json.dumps(config, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf8')
    sector_output = json.dumps(sectors, indent=2, allow_nan=False) + '\n'
    if sectors_raw.decode().replace('\r\n', '\n') != sector_output:
        sector_basket.write_text(sector_output, encoding='utf8')
    if output := os.environ.get('GITHUB_OUTPUT'):
        with open(output, 'a', encoding='utf8') as file:
            file.write(f'changed=true\n')


if __name__ == '__main__':
    main()
