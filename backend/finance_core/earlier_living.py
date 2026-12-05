"""Read-only compatibility for per-account balance observations."""
from datetime import date, timedelta
from decimal import Decimal

from finance_core.ledger import decimal_mul, decimal_sub, quantize_ratio
from finance_core.models_v2 import canonical_decimal
from finance_core.overview import balance_group, living_inputs, sum_titles
from finance_core.personal_finance import active_in, month_end
from finance_core.recorded_balances import balance_order


LIVING_SERIES = [('balance', 'living-balance', 'Living balance', 'asset'),
                 ('liabilities', 'living-liability', 'Living liabilities', 'liability')]


def boundary_date(observed: str) -> str:
    return month_end(observed).isoformat() if len(observed) == 7 else observed


def ordered_balances(observations: list[dict]) -> list[dict]:
    replaced = {row['supersedes'] for row in observations if row.get('supersedes')}
    latest = {}
    # Month end is a comparison boundary. The displayed date stays a month.
    for row in observations:
        if row['kind'] != 'balance' or row['id'] in replaced:
            continue
        observed = row.get('observedDate')
        boundary = boundary_date(observed or row['month'])
        key = (row['subjectId'], row['currency'], boundary)
        rank = (bool(observed), row['recordedAt'], row['id'])
        if key not in latest or rank > latest[key][0]:
            latest[key] = rank, {**row, 'observedDate': boundary, 'originalDate': observed or row['month']}
    return [row for _, row in latest.values()]


def read_boundary(group: list, unresolved: int) -> dict:
    readout = balance_group(group, unresolved)
    known = [row for account, row, _ in group if row and row['confirmed'] and account.get('classificationConfirmed', True)]
    if known:
        readout['earliestDate'] = min(known, key=balance_order)['originalDate']
        readout['lastDate'] = max(known, key=balance_order)['originalDate']
    return readout


def earlier_living(start: date, end: date, basis: str, state: dict, observations: list[dict]) -> dict:
    """Keep earlier readings separate from published balances and cash evidence."""
    balances = ordered_balances(observations)
    if not balances:
        return {}
    closing, _, _, closing_links = living_inputs(end, state, balances)
    opening, opening_links = {}, set()
    if basis == 'period' and start > date.min:
        opening, _, _, opening_links = living_inputs(start - timedelta(days=1), state, balances)

    def group_by_kind(rows, links, currency, kind):
        row = rows.get(currency, {})
        members = [(account, current, previous) for account, current, previous in row.get('livingAccounts', [])
                   if account['type'] == kind and (kind != 'asset' or account['id'] not in links)]
        return members, row.get('unresolvedEnded', {}).get(kind, 0)

    results = {}
    for currency in sorted(closing.keys() | opening.keys()):
        measures = {}
        for measure, kind in [('balance', 'asset'), ('liabilities', 'liability')]:
            latest, latest_gap = group_by_kind(closing, closing_links, currency, kind)
            if basis == 'record':
                prior = [(account, previous, None) for account, _, previous in latest
                         if not previous or active_in(account, previous['observedDate'][:7])]
                prior_gap = latest_gap
            else:
                prior, prior_gap = group_by_kind(opening, opening_links, currency, kind)
            # The published paths continue to own all comparable-record statistics.
            first = read_boundary([(account, current, None) for account, current, _ in prior], prior_gap)
            last = read_boundary([(account, current, None) for account, current, _ in latest], latest_gap)
            if first['knownSubtotal'] is None and last['knownSubtotal'] is None:
                continue
            inside_window = last['lastDate'] and (basis == 'record' or boundary_date(last['lastDate']) >= start.isoformat())
            same_scope = {item[0]['id'] for item in prior} == {item[0]['id'] for item in latest}
            delta = canonical_decimal(decimal_sub(Decimal(last['knownSubtotal']), Decimal(first['knownSubtotal']))) if (
                first['complete'] and last['complete'] and same_scope and inside_window) else None
            measures[measure] = {'opening': first, 'closing': last, 'delta': delta,
                                 'formula': sum_titles(account['name'] for account, _, _ in latest)}
        if measures:
            results[currency] = measures
    return results


def earlier_for_window(earlier: dict, published: dict | None, start: date, basis: str) -> dict | None:
    """Select fallback by measure without mixing earlier and published boundaries."""
    selected = {}
    for measure, pair in earlier.items():
        official = (published or {}).get(measure)
        day = pair['closing']['lastDate']
        if (not official or official['closing'] is None
                or (basis == 'period' and day and official['endDate'] < start.isoformat() <= boundary_date(day))):
            selected[measure] = pair
    return selected or None


def earlier_chart_days(currency, state, balances):
    owner = (state.get('settings') or {}).get('reportingPartyId')
    accounts = {row['id']: row for row in state['accounts'] if row['segment'] == 'living'
                and currency in row['allowedCommodityCodes']
                and (not owner or row.get('ownerPartyId') in (None, owner))}
    return {
        category: {row['observedDate'] for row in balances if row['currency'] == currency
                   and row['subjectId'] in accounts and accounts[row['subjectId']]['type'] == kind
                   and active_in(accounts[row['subjectId']], row['observedDate'][:7])}
        for _, category, _, kind in LIVING_SERIES
    }


def add_earlier_chart_series(history, currency, state, balances, days, fallback):
    """Keep the retained series independent of the summary's chosen source."""
    labels = history.get('recordLabels')
    published = {row['category'] for row in history['series']
                 if row['segment'] == 'living' and row['kind'] == 'total'}
    inputs = {}
    categories = []
    for measure, category, name, kind in LIVING_SERIES:
        prefix = 'earlier:' if category in published else ''
        carried = measure in fallback
        points = [None] * len(history['dates'])
        accounts = {}
        for index, day in enumerate(history['dates']):
            day_end = not labels or labels[index] == 'Day end'
            if not carried and (not day_end or day not in days[category]):
                continue
            as_of = date.fromisoformat(day)
            if not day_end:
                if as_of == date.min:
                    continue
                as_of -= timedelta(days=1)
            if as_of not in inputs:
                scopes, _, _, linked = living_inputs(as_of, state, balances)
                inputs[as_of] = scopes.get(currency, {}), linked
            scope, linked = inputs[as_of]
            group = [(account, current, prior) for account, current, prior in scope.get('livingAccounts', [])
                     if account['type'] == kind and (kind != 'asset' or account['id'] not in linked)]
            total = balance_group(group, scope.get('unresolvedEnded', {}).get(kind, 0))
            if total['complete']:
                points[index] = total['knownSubtotal']
            for account, current, _ in group:
                series = accounts.setdefault(account['id'], {
                    'id': prefix + 'living:' + account['id'], 'name': account['name'], 'segment': 'living',
                    'kind': 'account', 'category': category, 'formula': account['name'],
                    'points': [None] * len(history['dates']),
                })
                if (current and current['confirmed'] and account.get('classificationConfirmed', True)
                        and not (account.get('status') == 'inactive' and not account.get('endMonth'))):
                    series['points'][index] = current['amount']
        if not accounts:
            continue
        categories.append(category)
        history['series'].append({'id': prefix + category + ':total', 'name': name, 'segment': 'living',
                                  'kind': 'total', 'category': category, 'points': points,
                                  'formula': sum_titles(row['name'] for row in accounts.values())})
        last = [Decimal(row['points'][-1]) for row in accounts.values() if row['points'][-1] is not None]
        whole = Decimal(points[-1]) if points[-1] is not None else None
        if whole is not None and whole > 0 and all(amount >= 0 for amount in last):
            for row in accounts.values():
                amount = row['points'][-1]
                if amount is not None:
                    row['sharePercent'] = canonical_decimal(quantize_ratio(decimal_mul(Decimal(amount), Decimal(100)), whole, 2))
        history['series'].extend(accounts.values())
    return categories
