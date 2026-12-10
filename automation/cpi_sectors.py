"""Goods and services weights and household-operations price reconstruction."""
from io import BytesIO

import numpy as np
import pandas as pd

from cpi_ismi import BULK, calculate_momentum, fetch, series_ids as component_ids

AGGREGATES = {'goods': 'SAC', 'services': 'SAS'}
HOUSEHOLD_CODES = {'total': 'SAH3', 'goods': 'SAH31', 'operations': 'SEHP'}
HOUSEHOLD = {name: 'CUUR0000' + code for name, code in HOUSEHOLD_CODES.items()}
BLS_TREE = 'https://blsmon1.bls.gov/cpi/additional-resources/cpi-aggregate-items.xlsx'


def series_ids(config):
    ids = [sid for era in config['eras'] for sid in component_ids(era)]
    return list(dict.fromkeys([*ids, *HOUSEHOLD.values(), *('CUUR0000' + code for code in AGGREGATES.values())]))


def era_for(config, month):
    return next(era for era in reversed(config['eras']) if era['from'] <= str(month))


def discover_weights(era, year):
    tree = pd.read_excel(BytesIO(fetch(BLS_TREE)), header=1)
    memberships = {r[0]: frozenset(r[2].split(', ')) for r in tree.itertuples(index=False, name=None)}
    all_items = memberships['SA0']
    for code in sorted(all_items):
        memberships.setdefault(code, frozenset({code}))
    goods, services = (memberships[code] for code in AGGREGATES.values())
    if goods & services or goods | services != all_items:
        raise ValueError('BLS goods and services classification changed')
    for group, root in AGGREGATES.items():
        used = set()
        for item in era['categories']:
            if item['group'] != group:
                continue
            pieces = memberships[item['code']]
            if used & pieces:
                raise ValueError(f'BLS {group} definitions now overlap')
            used.update(pieces)
        if used != memberships[root]:
            raise ValueError(f'BLS {group} classification no longer reconciles')

    raw = pd.read_csv(BytesIO(fetch(BULK + 'aspect')), dtype=str, sep='\t')
    raw.columns = raw.columns.str.strip()
    rows = raw[['series_id', 'year', 'period', 'aspect_type', 'value']].apply(lambda col: col.str.strip())
    rows = rows.loc[rows.series_id.str.startswith('CUUR0000') & rows.year.eq(str(year + 1))
                    & rows.period.eq('M01') & rows.aspect_type.eq('I1')]
    published = {row.series_id[8:]: float(row.value) for row in rows.itertuples()
                 if row.series_id[8:] in memberships and row.value.replace('.', '', 1).isdigit()}
    known_codes = list(published)
    universe = sorted(all_items)

    def vectors(codes):
        return np.array([[basic in memberships[code] for basic in universe] for code in codes], dtype=float)

    design = vectors(known_codes)
    pinv = np.linalg.pinv(design, rcond=1e-8) if known_codes else None
    observed = np.array(list(published.values()))

    def weight(code):
        if code in published:
            return published[code]
        if pinv is not None:
            target = vectors([code])[0]
            coeff = target @ pinv
            if np.max(np.abs(coeff @ design - target)) < 1e-8:
                return float(coeff @ observed)
        raise ValueError(f'BLS December {year} weight is not yet identified for {code}')

    return {
        'groups': {group: published[code] for group, code in AGGREGATES.items()},
        'weights': {item['code']: weight(item['code']) for item in era['categories']},
        'household': {code: weight(code) for code in ('SAH3', 'SAH31')},
    }


def annual_weights(era, year):
    vintage = era['december_weights']
    if str(year) not in vintage:
        vintage[str(year)] = discover_weights(era, year)
    entry = vintage[str(year)]
    weights = pd.Series(entry['weights'])
    if not np.isfinite(weights).all() or (weights <= 0).any():
        raise ValueError(f'Invalid BLS CPI sector weights for December {year}')
    if abs(sum(entry['groups'].values()) - 100) > .002:
        raise ValueError(f'BLS CPI sector shares do not sum to 100 for December {year}')
    for group, expected in entry['groups'].items():
        codes = [item['code'] for item in era['categories'] if item['group'] == group]
        if abs(weights[codes].sum() - expected) > .01:
            raise ValueError(f'December {year} {group} weights differ from the BLS total')
    return weights


def household_operations(prices, config):
    frame = prices[list(HOUSEHOLD.values())].set_axis(list(HOUSEHOLD), axis=1)
    fitted = pd.Series(np.nan, index=frame.index)
    for month in frame.loc['2010-01':].index:
        if pd.notna(frame.at[month, 'operations']):
            continue
        year = month.year - 1
        december = pd.Period(f'{year}-12', 'M')
        era = era_for(config, month)
        annual_weights(era, year)
        anchor = frame.loc[december]
        base = anchor.operations if pd.notna(anchor.operations) else fitted.at[december]
        if not np.isfinite(base):
            continue
        weights = era['december_weights'][str(year)]['household']
        total, goods = weights['SAH3'], weights['SAH31']
        if not 0 < goods < total:
            raise ValueError(f'Invalid BLS household weights for December {year}')
        current = frame.loc[month]
        fitted.at[month] = base * (total * current.total / anchor.total -
                                   goods * current.goods / anchor.goods) / (total - goods)
    return prices.assign(**{HOUSEHOLD['operations']: frame.operations.combine_first(fitted.where(fitted > 0))})


def calculate(prices, config, months):
    if not len(months):
        return []
    prices = household_operations(prices, config)
    ids = {group: 'CUUR0000' + code for group, code in AGGREGATES.items()}
    rows = []
    for era in config['eras']:
        dates = [month for month in months if era is era_for(config, month)]
        if not dates:
            continue
        categories = era['categories']
        groups = [(name, np.array([item['group'] == name for item in categories])) for name in ids]
        rows.extend(calculate_momentum(prices, categories, dates, groups, lambda year: annual_weights(era, year), ids))
    return rows
