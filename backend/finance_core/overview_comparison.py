"""The dashboard's complete-record and ledger-cash measurement basis."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from functools import cache

from finance_core.balance_movement import movement, sample_statistics
from finance_core.earlier_living import (
    LIVING_SERIES, add_earlier_chart_series, boundary_date, earlier_chart_days, earlier_group, earlier_living,
    ordered_balances, read_boundary,
)
from finance_core.ledger import decimal_add, decimal_mul, decimal_sub, decimal_sum, quantize_ratio
from finance_core.living_review import balance_point, living_review, scope_accounts
from finance_core.models_v2 import canonical_decimal
from finance_core.monthly_plans import plan_summary, versioned_plan_window
from finance_core.overview import asset_valuations, balance_group, living_inputs, sum_titles, total_assets
from finance_core.overview_history import account_history
from finance_core.personal_finance import active_in, effective_date, ledger_at


def cash_movement(start, end, basis, events):
    if not events:
        return movement(start, end, basis, [])
    dates = []
    if basis == 'record':
        balance = decimal_sum(row[3] for row in events[:-3])
        for day, _, _, amount in events[-3:]:
            balance = decimal_add(balance, amount)
            dates.append((day, (), balance))
        return movement(start, end, basis, dates)
    opening = decimal_sum(row[3] for row in events if row[0] < start)
    by_day = defaultdict(Decimal)
    for day, _, _, amount in events:
        if start <= day <= end:
            by_day[day] = decimal_add(by_day[day], amount)
    change = decimal_sum(by_day.values())
    before = start - timedelta(days=1) if start > date.min else None
    return {'startDate': before.isoformat() if before else None, 'endDate': end.isoformat(),
            'opening': canonical_decimal(opening), 'closing': canonical_decimal(decimal_add(opening, change)),
            'delta': canonical_decimal(change), 'statistics': sample_statistics(list(by_day.values())), 'coverage': 'exact'}


def published_history(history, records, currency):
    members = {}
    for record in records:
        for row in record['scope']:
            if row['currency'] == currency and not row['linked']:
                members[row['accountId']] = row
    amounts, cursor = {}, 0
    totals = {'balance': [], 'liabilities': []}
    current = dict.fromkeys(totals)
    values = {key: [] for key in members}
    labels = history.get('recordLabels')
    for index, day in enumerate(history['dates']):
        while cursor < len(records) and (records[cursor]['observedDate'] < day or (
                records[cursor]['observedDate'] == day and (labels is None or labels[index] == 'Day end'))):
            record = records[cursor]
            unlinked = {item['accountId'] for item in record['scope'] if not item['linked']}
            amounts = {item['accountId']: item['amount'] for item in record['balances'] if item['accountId'] in unlinked}
            for measure in totals:
                total = balance_point(record, currency, measure)[2]
                current[measure] = canonical_decimal(total) if total is not None else None
            cursor += 1
        for key in members:
            values[key].append(amounts.get(key))
        for measure, points in totals.items():
            points.append(current[measure])
    for measure, category, name, kind in LIVING_SERIES:
        group = [row for row in members.values() if row['type'] == kind]
        if not group:
            continue
        points = totals[measure]
        total = points[-1]
        history['series'].append({'id': category + ':total', 'name': name, 'segment': 'living', 'kind': 'total',
                                  'category': category, 'points': points, 'formula': sum_titles(row['name'] for row in group)})
        display = [values[row['accountId']][-1] for row in group]
        share_known = total is not None and Decimal(total) > 0 and all(item is None or Decimal(item) >= 0 for item in display)
        for row, amount in zip(group, display):
            history['series'].append({
                'id': 'living:' + row['accountId'], 'name': row['name'], 'segment': 'living', 'kind': 'account',
                'category': category, 'points': values[row['accountId']], 'formula': row['name'],
                'sharePercent': canonical_decimal(quantize_ratio(decimal_mul(Decimal(amount), Decimal(100)), Decimal(total), 2))
                if share_known and amount is not None else None,
            })


def compatible_chart_history(plot_start, plot_end, currency, earlier, balances, state, ledger, blocked, records, cash_records):
    days = earlier_chart_days(currency, state, balances)
    observed_days = {day for category_days in days.values() for day in category_days
                     if cash_records is not None or plot_start.isoformat() <= day <= plot_end.isoformat()}
    if not observed_days and not earlier:
        return None
    observed_days.update(item['observedDate'] for item in records)
    if cash_records is not None and observed_days:
        plot_days = observed_days | {day for day, _, _ in cash_records}
        plot_start, plot_end = date.fromisoformat(min(plot_days)), date.fromisoformat(max(plot_days))
    history = account_history(plot_start, plot_end, currency, [], [], state, ledger, blocked, set(), {},
                              observed_days=observed_days, cash_records=cash_records)
    published_history(history, records, currency)
    categories = add_earlier_chart_series(history, currency, state, balances, days, earlier or {})
    return {**history, 'earlierCategories': categories} if categories else None


def _published_boundary(record, currency, measure, kind):
    scope = [row for row in record['scope'] if row['currency'] == currency
             and row['type'] == kind and not row['linked']]
    if not scope:
        return None
    day = record['observedDate']
    amount = balance_point(record, currency, measure)[2]
    return {'knownSubtotal': canonical_decimal(amount) if amount is not None else None,
            'complete': amount is not None, 'knownAccounts': len(scope), 'accounts': len(scope),
            'unresolvedAccounts': 0, 'earliestDate': day, 'lastDate': day,
            'lastRecordedAt': record['publishedAt'], 'previousDate': None,
            'previousRecordedAt': None, 'lastChange': None}


def _retained_boundary(day, currency, state, balances, kind):
    scopes, _, _, links = living_inputs(day, state, balances)
    scope = scopes.get(currency, {})
    group, unresolved = earlier_group(scope, links, kind)
    exact = [(account, row if row and row['observedDate'] == day.isoformat() else None, None)
             for account, row, _ in group]
    boundary = read_boundary(exact, unresolved)
    return boundary, sum_titles(account['name'] for account, _, _ in group)


def range_living(start, end, state, balances, records):
    """Compare the totals of actual Living samples at the edges of the window."""
    if start > end:
        return {}
    owner = (state.get('settings') or {}).get('reportingPartyId')
    candidates = defaultdict(dict)
    published_by_date = defaultdict(dict)
    for record in records:
        day = record['observedDate']
        if not start.isoformat() <= day <= end.isoformat():
            continue
        for measure, _, _, kind in LIVING_SERIES:
            if any(row['currency'] in {item['code'] for item in state['commodities'] if item['kind'] == 'currency'}
                   and row['type'] == kind and not row['linked'] for row in record['scope']):
                for currency in {row['currency'] for row in record['scope']
                                 if row['type'] == kind and not row['linked']}:
                    published_by_date[(currency, measure)][day] = record
                    candidates[(currency, measure)][day] = 'published'

    accounts = {row['id']: row for row in state['accounts'] if row['segment'] == 'living'
                and (not owner or row.get('ownerPartyId') in (None, owner))}
    for row in balances:
        day = row.get('observedDate')
        account = accounts.get(row['subjectId'])
        if (not day or not start.isoformat() <= day <= end.isoformat() or not account
                or account['type'] == 'asset' and account['id'] in {
                    asset.get('linkedAccountId') for asset in state.get('assets', [])}):
            continue
        for measure, category, _, kind in LIVING_SERIES:
            if (account['type'] == kind and row['currency'] in account['allowedCommodityCodes']
                    and active_in(account, day[:7])):
                candidates[(row['currency'], measure)].setdefault(day, 'earlier')

    result = defaultdict(dict)
    currency_codes = {item['code'] for item in state['commodities'] if item['kind'] == 'currency'}
    for (currency, measure), days in candidates.items():
        kind = next(kind for key, _, _, kind in LIVING_SERIES if key == measure)
        selected_days = sorted(days)
        boundaries = []
        for day_text in (selected_days[0], selected_days[-1]):
            day = date.fromisoformat(day_text)
            source = days[day_text]
            published = published_by_date[(currency, measure)].get(day_text) if source == 'published' else None
            if published:
                point = _published_boundary(published, currency, measure, kind)
                formula = sum_titles(row['name'] for row in published['scope']
                                     if row['currency'] == currency and row['type'] == kind and not row['linked'])
            else:
                point, formula = _retained_boundary(day, currency, state, balances, kind)
                source = 'earlier'
            boundaries.append((point, formula, source))
        (opening, _, opening_source), (closing, formula, closing_source) = boundaries
        delta = None
        if (opening['complete'] and closing['complete']
                and opening['knownSubtotal'] is not None and closing['knownSubtotal'] is not None):
            delta = canonical_decimal(decimal_sub(Decimal(closing['knownSubtotal']), Decimal(opening['knownSubtotal'])))
        result[currency][measure] = {
            'opening': opening, 'closing': closing, 'delta': delta, 'formula': formula,
            'openingSource': opening_source, 'closingSource': closing_source,
        }
    return dict(result)


def range_investment_cash(start, end, events):
    samples = [row for row in events if start <= row[0] <= end]
    if not samples:
        return None
    first_day, last_day = samples[0][0], samples[-1][0]
    balance = Decimal(0)
    opening = closing = None
    for day, _, _, amount in events:
        balance = decimal_add(balance, amount)
        if day == first_day:
            opening = balance
        if day == last_day:
            closing = balance
    if opening is None or closing is None:
        return None
    return {'openingDate': first_day.isoformat(), 'closingDate': last_day.isoformat(),
            'opening': canonical_decimal(opening), 'closing': canonical_decimal(closing),
            'delta': canonical_decimal(decimal_sub(closing, opening))}


def eligible_assets(state, day):
    owner = (state.get('settings') or {}).get('reportingPartyId')
    return [item for item in state['assets'] if item['ownerPartyId'] == owner
            and effective_date(item['purchasedDate']) <= day
            and (not item.get('disposedMonth') or item['disposedMonth'] >= day.isoformat()[:7])]


def range_total_assets(currency, pair, state):
    boundaries, scopes, formulas = {}, {}, {}
    for edge in ('opening', 'closing'):
        balance = pair[edge]
        day_text = balance['lastDate'] or balance['earliestDate']
        if not day_text:
            return None
        day = date.fromisoformat(day_text)
        assets = [item for item in eligible_assets(state, day) if item['currency'] == currency]
        scopes[edge] = {item['id'] for item in assets}
        formulas[edge] = sum_titles([pair['formula']] + [f"{item['name']} valuation × ownership share" for item in assets])
        boundaries[edge] = total_assets(balance, asset_valuations(currency, assets, state, day))
    opening, closing = boundaries['opening'], boundaries['closing']
    delta = None
    if (pair['delta'] is not None and scopes['opening'] == scopes['closing']
            and opening['complete'] and closing['complete']
            and opening['knownSubtotal'] is not None and closing['knownSubtotal'] is not None):
        delta = canonical_decimal(decimal_sub(Decimal(closing['knownSubtotal']), Decimal(opening['knownSubtotal'])))
    return {'openingDate': pair['opening']['lastDate'] or pair['opening']['earliestDate'],
            'closingDate': pair['closing']['lastDate'] or pair['closing']['earliestDate'],
            'opening': opening, 'closing': closing, 'delta': delta, 'formula': formulas['closing']}


def period_chart_history(start, end, currency, state, balances, ledger, blocked, records):
    """Plot only dated samples inside Period; carried readings remain outside this chart contract."""
    owner = (state.get('settings') or {}).get('reportingPartyId')
    accounts = {row['id']: row for row in state['accounts'] if row['segment'] == 'living'
                and currency in row['allowedCommodityCodes']
                and (not owner or row.get('ownerPartyId') in (None, owner))}
    linked_accounts = {asset.get('linkedAccountId') for asset in state.get('assets', []) if asset.get('linkedAccountId')}
    in_range_balances = [row for row in balances if start.isoformat() <= row.get('observedDate', '') <= end.isoformat()
                         and row['currency'] == currency and row['subjectId'] in accounts
                         and row['subjectId'] not in linked_accounts
                         and active_in(accounts[row['subjectId']], row['observedDate'][:7])]
    in_range_records = [row for row in records if start.isoformat() <= row['observedDate'] <= end.isoformat()
                        and any(member['currency'] == currency and not member['linked'] for member in row['scope'])]
    cash_accounts = [row for row in state['accounts'] if row['segment'] == 'investment' and row['type'] == 'asset'
                     and row['subtype'].strip().casefold() == 'cash' and currency in row['allowedCommodityCodes']]
    cash_events = defaultdict(list)
    cash_days = defaultdict(set)
    for posting in state['postings']:
        if posting['account_id'] not in {row['id'] for row in cash_accounts} or posting['commodity_code'] != currency:
            continue
        identifier = posting['entry_id']
        if identifier not in ledger['entries']:
            continue
        day = ledger['dates'][identifier]
        signed = Decimal(posting['units']) if posting['side'] == 'debit' else Decimal(posting['units']).copy_negate()
        cash_events[posting['account_id']].append((day, identifier, signed))
        if start <= day <= end:
            cash_days[posting['account_id']].add(day.isoformat())

    days = {row['observedDate'] for row in in_range_balances}
    days.update(row['observedDate'] for row in in_range_records)
    days.update(day for values in cash_days.values() for day in values)
    dates = sorted(days)
    indices = {day: index for index, day in enumerate(dates)}
    series = []
    earlier_categories = []
    published_by_date = {row['observedDate']: row for row in in_range_records}

    for measure, category, name, kind in LIVING_SERIES:
        published_accounts = {}
        published_total = [None] * len(dates)
        published_sampled = [False] * len(dates)
        for record in in_range_records:
            day = record['observedDate']
            member_rows = [row for row in record['scope'] if row['currency'] == currency
                           and row['type'] == kind and not row['linked']]
            if not member_rows:
                continue
            index = indices[day]
            amount = balance_point(record, currency, measure)[2]
            published_total[index] = canonical_decimal(amount) if amount is not None else None
            published_sampled[index] = True
            balances_by_id = {row['accountId']: row['amount'] for row in record['balances']}
            for member in member_rows:
                account = published_accounts.setdefault(member['accountId'], {
                    'id': 'living:' + member['accountId'], 'name': member['name'], 'segment': 'living',
                    'category': category, 'kind': 'account', 'formula': member['name'],
                    'points': [None] * len(dates), 'sampled': [False] * len(dates),
                })
                account['points'][index] = balances_by_id.get(member['accountId'])
                account['sampled'][index] = True
        if published_sampled and any(published_sampled):
            if published_accounts:
                total_id = category + ':total'
                series.append({'id': total_id, 'name': name, 'segment': 'living', 'kind': 'total',
                               'category': category, 'points': published_total,
                               'sampled': published_sampled,
                               'formula': sum_titles(row['name'] for row in published_accounts.values())})
                series.extend(published_accounts.values())

        retained_rows = [row for row in in_range_balances if row['currency'] == currency
                         and row['subjectId'] in accounts and accounts[row['subjectId']]['type'] == kind
                         and active_in(accounts[row['subjectId']], row['observedDate'][:7])]
        if retained_rows:
            has_published_category = any(row['category'] == category and row['segment'] == 'living'
                                         and row['kind'] == 'total' and not row['id'].startswith('earlier:')
                                         for row in series)
            prefix = 'earlier:' if has_published_category else ''
            retained_accounts = {}
            retained_total = [None] * len(dates)
            retained_sampled = [False] * len(dates)
            exact_by_key = {(row['subjectId'], row['observedDate']): row for row in retained_rows}
            for row in retained_rows:
                account = accounts[row['subjectId']]
                if account.get('status') == 'inactive' and not account.get('endMonth'):
                    continue
                index = indices[row['observedDate']]
                if row['observedDate'] in published_by_date and any(
                        item['currency'] == currency and item['type'] == kind and not item['linked']
                        for item in published_by_date[row['observedDate']]['scope']):
                    continue
                chart = retained_accounts.setdefault(account['id'], {
                    'id': prefix + 'living:' + account['id'], 'name': account['name'], 'segment': 'living',
                    'category': category, 'kind': 'account', 'formula': account['name'],
                    'points': [None] * len(dates), 'sampled': [False] * len(dates),
                })
                chart['sampled'][index] = True
                if row['confirmed'] and account.get('classificationConfirmed', True):
                    chart['points'][index] = row['amount']

            for day_text, index in indices.items():
                exact_on_day = [row for row in retained_rows if row['observedDate'] == day_text]
                if not exact_on_day:
                    continue
                if day_text in published_by_date and any(
                        item['currency'] == currency and item['type'] == kind and not item['linked']
                        for item in published_by_date[day_text]['scope']):
                    continue
                day = date.fromisoformat(day_text)
                scopes, _, _, links = living_inputs(day, state, balances)
                group, unresolved = earlier_group(scopes.get(currency, {}), links, kind)
                exact = [(account, current if current and current['observedDate'] == day_text else None, None)
                         for account, current, _ in group]
                readout = balance_group(exact, unresolved)
                retained_sampled[index] = True
                if readout['complete']:
                    retained_total[index] = readout['knownSubtotal']
            if retained_accounts:
                earlier_categories.append(category)
                series.append({'id': prefix + category + ':total', 'name': name, 'segment': 'living',
                               'kind': 'total', 'category': category, 'points': retained_total,
                               'sampled': retained_sampled,
                               'formula': sum_titles(row['name'] for row in retained_accounts.values())})
                series.extend(retained_accounts.values())

    for account in cash_accounts:
        values = sorted(cash_events[account['id']], key=lambda item: (item[0], ledger['entries'][item[1]]['posted_at'], item[1]))
        if not values or not cash_days[account['id']]:
            continue
        points, sampled, current, cursor = [None] * len(dates), [False] * len(dates), Decimal(0), 0
        for day_text, index in indices.items():
            day = date.fromisoformat(day_text)
            while cursor < len(values) and values[cursor][0] <= day:
                current = decimal_add(current, values[cursor][2])
                cursor += 1
            if day_text in cash_days[account['id']]:
                sampled[index] = True
            if not blocked:
                points[index] = canonical_decimal(current)
        series.append({'id': 'investment:' + account['id'], 'name': account['name'], 'segment': 'investment',
                       'category': 'investment-cash', 'kind': 'account', 'points': points, 'sampled': sampled,
                       'formula': account['name']})
    cash_members = [row for row in series if row['category'] == 'investment-cash' and row['kind'] == 'account']
    if cash_members:
        cash_total, cash_sampled = [], []
        for index in range(len(dates)):
            amounts = [row['points'][index] for row in cash_members]
            has_sample = any(row['sampled'][index] for row in cash_members)
            cash_sampled.append(has_sample)
            cash_total.append(canonical_decimal(decimal_sum(Decimal(value) for value in amounts))
                              if has_sample and not blocked and all(value is not None for value in amounts) else None)
        series.insert(0, {'id': 'investment-cash:total', 'name': 'Investment cash', 'segment': 'investment',
                          'category': 'investment-cash', 'kind': 'total', 'points': cash_total,
                          'sampled': cash_sampled, 'formula': sum_titles(row['name'] for row in cash_members)})
    for total in (row for row in series if row['segment'] == 'living' and row['kind'] == 'total'):
        sample_indexes = [index for index, sampled in enumerate(total.get('sampled', [])) if sampled]
        if not sample_indexes:
            continue
        index = sample_indexes[-1]
        total_amount = total['points'][index]
        if total_amount is None or Decimal(total_amount) <= 0:
            continue
        prefix = 'earlier:' if total['id'].startswith('earlier:') else ''
        members = [row for row in series if row['segment'] == 'living' and row['kind'] == 'account'
                   and row['category'] == total['category'] and row['id'].startswith(prefix + 'living:')]
        amounts = [row['points'][index] for row in members]
        if any(value is not None and Decimal(value) < 0 for value in amounts):
            continue
        for row, amount in zip(members, amounts):
            row['sharePercent'] = canonical_decimal(
                quantize_ratio(decimal_mul(Decimal(amount), Decimal(100)), Decimal(total_amount), 2)) if amount is not None else None
    return {'dates': dates, 'series': series, 'basis': 'period-discrete-samples',
            'earlierCategories': earlier_categories}


def asset_balance(currency, scope, latest):
    """Project the last published snapshot onto the eligible account scope at the asset cutoff."""
    eligible = [row for row in scope if row['currency'] == currency and row['type'] == 'asset' and not row['linked']]
    recorded = [row for row in (latest or {}).get('scope', []) if row['currency'] == currency]
    known_ids = {row['accountId'] for row in recorded if row['type'] == 'asset' and not row['linked']}
    matched = known_ids & {row['accountId'] for row in eligible if row['classified']}
    known = [Decimal(row['amount']) for row in (latest or {}).get('balances', []) if row['accountId'] in matched]
    amount = canonical_decimal(decimal_sum(known)) if known or (recorded and not eligible) else None
    return {'knownSubtotal': amount, 'complete': len(known) == len(eligible),
            'accounts': len(eligible), 'unresolvedAccounts': 0}, eligible


def earlier_to_published(start, basis, state, records, balances):
    """Compare retained coverage to a published close when no published opening exists."""
    if not records or not balances or (basis == 'record' and len(records) > 1):
        return {}
    first_day = date.fromisoformat(records[0]['observedDate'])
    boundary = first_day if basis == 'record' else start
    owner = (state.get('settings') or {}).get('reportingPartyId')
    if boundary == date.min or first_day < boundary or not owner or any(row['ownerPartyId'] != owner for row in records):
        return {}
    cutoff = boundary - timedelta(days=1)
    currencies, _, _, links = living_inputs(cutoff, state, balances)

    def members(scope, currency, kind):
        return {(row['accountId'], row['cash']) for row in scope
                if row['currency'] == currency and row['type'] == kind and not row['linked']}

    @cache
    def eligible(day, currency, kind):
        scope = scope_accounts(state['accounts'], state['assets'], owner, date.fromisoformat(day))
        return members([row for row in scope if row['classified']], currency, kind)

    results = {}
    for currency, scope in currencies.items():
        for measure, _, _, kind in LIVING_SERIES:
            group, unresolved = earlier_group(scope, links, kind)
            opening = read_boundary(group, unresolved)
            if not opening['complete']:
                continue
            opening_scope = eligible(cutoff.isoformat(), currency, kind)
            if {account['id'] for account, _, _ in group} != {key for key, _ in opening_scope}:
                continue
            if any(members(row['scope'], currency, kind) != opening_scope for row in records):
                continue
            if any(account['id'] not in {key for key, _ in eligible(row['observedDate'], currency, kind)}
                   for account, row, _ in group):
                continue
            _, _, closing = balance_point(records[-1], currency, measure)
            results.setdefault(currency, {})[measure] = {
                'opening': opening, 'closing': canonical_decimal(closing), 'endDate': records[-1]['observedDate'],
                'delta': canonical_decimal(decimal_sub(closing, Decimal(opening['knownSubtotal']))),
            }
    return results


def overview_comparison(start: date, end: date, basis: str, state: dict, records: list, versions: list) -> dict:
    owner = (state.get('settings') or {}).get('reportingPartyId')
    scope = scope_accounts(state['accounts'], state['assets'], owner, end)
    earlier_balances = [row for row in ordered_balances(state['observations']) if row['observedDate'] <= end.isoformat()]
    earlier = earlier_living(start, end, basis, state, earlier_balances)
    review = living_review(start, end, basis, records, scope, {}, {}, versions, [], earlier=earlier)
    living = {item['currency']: item for item in review['currencies']}
    ledger, issues = ledger_at(state, end)
    accounts = {item['id']: item for item in state['accounts']}
    blocked = any(issue['code'] in {'INVALID_POSTED_DATE', 'UNREGISTERED_ACCOUNT', 'POSTING_SOURCE_CONFLICT'} for issue in issues) or any(
        item['segment'] == 'investment' and not item.get('classificationConfirmed', True) for item in accounts.values())
    eligible = {item['id']: item for item in accounts.values() if item['segment'] == 'investment' and item['type'] == 'asset'
                and item['subtype'].strip().casefold() == 'cash'}
    currency_codes = {item['code'] for item in state['commodities'] if item['kind'] == 'currency'}
    events = defaultdict(list)
    for identifier, currencies in ledger['cashByEntry'].items():
        event = ledger['entries'][identifier]
        for currency, amount in currencies.items():
            if currency in currency_codes:
                events[currency].append((ledger['dates'][identifier], event['posted_at'], identifier, amount))

    records = [item for item in records if item['observedDate'] <= end.isoformat()]
    latest = records[-1] if records else None
    mixed_changes = earlier_to_published(start, basis, state, records, earlier_balances)
    range_living_by_currency = range_living(start, end, state, earlier_balances, records) if basis == 'period' else {}
    records_by_date = {item['observedDate']: item for item in records}
    plan_start, plan_end = (date.fromisoformat(review[key]) for key in ('startDate', 'endDate'))
    covered, used, occurrences = versioned_plan_window(versions, plan_start, plan_end) if basis == 'period' or len(records) > 1 else (False, [], [])
    currencies = set(living) | set(events)
    for account in eligible.values():
        currencies.update(set(account['allowedCommodityCodes']) & currency_codes)
    assets = eligible_assets(state, end)
    opening_assets = eligible_assets(state, start) if basis == 'period' else []
    currencies.update(item['currency'] for item in assets)
    items = []
    for currency in sorted(currencies):
        relevant = [row for row in (latest or {}).get('scope', []) if row['currency'] == currency]
        measures = living.get(currency) or {name: movement(start, end, basis, []) for name in ('balance', 'liabilities', 'wealth')}
        living_balances = {}
        for name, kind in [('balance', 'asset'), ('liabilities', 'liability')]:
            members = [row for row in relevant if row['type'] == kind and not row['linked']]
            measure = measures[name]
            current_count = sum(row['currency'] == currency and row['type'] == kind and not row['linked'] for row in scope)
            measurement_count = len(members) if measure['closing'] is not None else 0
            previous = records_by_date.get(measure['startDate'])
            living_balances[name] = {'knownSubtotal': measure['closing'], 'complete': measure['closing'] is not None,
                                     'knownAccounts': measurement_count, 'accounts': max(current_count, measurement_count),
                                     'unresolvedAccounts': 0, 'earliestDate': measure['endDate'], 'lastDate': measure['endDate'],
                                     'lastRecordedAt': latest['publishedAt'] if latest and relevant else None,
                                     'previousDate': measure['startDate'],
                                     'previousRecordedAt': previous['publishedAt'] if previous and measure['opening'] is not None else None,
                                     'lastChange': measure['delta']}
        currency_assets = [item for item in assets if item['currency'] == currency]
        asset_inputs, asset_accounts = asset_balance(currency, scope, latest)
        valuations = asset_valuations(currency, currency_assets, state, end)
        asset_total = total_assets(asset_inputs, valuations)
        valuation_delta = None
        if basis == 'period' and valuations['complete']:
            opening_valuations = asset_valuations(currency, [item for item in opening_assets if item['currency'] == currency], state, start)
            if opening_valuations['complete']:
                valuation_delta = canonical_decimal(decimal_sub(Decimal(valuations['knownSubtotal']),
                                                                Decimal(opening_valuations['knownSubtotal'])))
        earlier_readout = measures.get('earlierLiving')
        available_earlier = earlier.get(currency, {})
        retained_living = {
            name: pair for name, pair in available_earlier.items()
            if name not in (earlier_readout or {}) and pair['closing']['knownSubtotal'] is not None
        } or None
        mixed = mixed_changes.get(currency)
        earlier_balance = (earlier_readout or {}).get('balance')
        earlier_assets = total_assets(earlier_balance['closing'], valuations) if (
            earlier_balance and earlier_balance['closing']['knownSubtotal'] is not None) else None
        cash_events = [] if blocked else sorted(events[currency])
        investment = cash_movement(start, end, basis, cash_events)
        if basis == 'record':
            chart_records = records
            drawn_events = cash_events
            plot_candidates = [date.fromisoformat(item['observedDate']) for item in chart_records] + [row[0] for row in drawn_events]
            plot_start = min(plot_candidates, default=end)
            plot_end = max(plot_candidates, default=end)
        else:
            prior = [item for item in records if item['observedDate'] < start.isoformat()]
            chart_records = prior[-1:] + [item for item in records if item['observedDate'] >= start.isoformat()]
            drawn_events = [row for row in cash_events if row[0] >= start]
            plot_start = min(start - timedelta(days=1) if start > date.min else start,
                             date.fromisoformat(prior[-1]['observedDate']) if prior else start)
            plot_end = end
        cash_records = [(day.isoformat(), stamp, key) for day, stamp, key, _ in drawn_events] if basis == 'record' else None
        history = account_history(
            plot_start, plot_end, currency, [], [], state, ledger, blocked, set(), {},
            observed_days=[item['observedDate'] for item in chart_records],
            cash_records=cash_records,
        )
        published_history(history, chart_records, currency)
        earlier_start = plot_start
        if basis == 'period':
            # A subtotal can use several dates. Keep the earliest contributing
            # observation selectable, including carried readings before the window.
            boundaries = [pair[edge] for pair in available_earlier.values() for edge in ('opening', 'closing')]
            boundaries.extend(pair['opening'] for pair in (mixed or {}).values())
            for point in boundaries:
                if point['earliestDate']:
                    earlier_start = min(earlier_start, date.fromisoformat(boundary_date(point['earliestDate'])))
        chart_history = compatible_chart_history(
            earlier_start, plot_end, currency, earlier_readout,
            earlier_balances, state, ledger, blocked, chart_records, cash_records)
        period_history = (period_chart_history(start, end, currency, state, earlier_balances, ledger, blocked, records)
                          if basis == 'period' else None)
        range_pair = range_living_by_currency.get(currency)
        range_assets = range_total_assets(currency, range_pair['balance'], state) if range_pair and range_pair.get('balance') else None
        plan_items = [item for item in occurrences if item['currency'] == currency]
        plan = plan_summary(covered, used, plan_items)
        balance_formula = sum_titles(row['name'] for row in relevant if row['type'] == 'asset' and not row['linked'])
        liability_formula = sum_titles(row['name'] for row in relevant if row['type'] == 'liability')
        cash_formula = sum_titles(row['name'] for row in eligible.values() if currency in row['allowedCommodityCodes'])
        inflow = sum_titles(item['name'] for item in plan_items if item['kind'] == 'income')
        outflow = sum_titles(item['name'] for item in plan_items if item['kind'] == 'expense')
        ranked_records = records[-3:] if basis == 'record' else chart_records
        biggest_living = max(((record, row, member) for record in ranked_records
                              if basis == 'record' or record['observedDate'] >= start.isoformat()
                              for row in record['balances'] for member in record['scope']
                              if row['accountId'] == member['accountId'] and member['currency'] == currency and not member['linked']),
                             key=lambda value: Decimal(value[1]['amount']).copy_abs(), default=None)
        ranked_events = drawn_events[-3:] if basis == 'record' else drawn_events
        biggest_cash = max(ranked_events, key=lambda item: item[3].copy_abs(), default=None)
        items.append({
            'currency': currency, 'history': history, 'chartHistory': chart_history, 'periodChartHistory': period_history,
            'plans': plan, 'earlierLiving': earlier_readout,
            'rangeLiving': range_pair, 'rangeInvestmentCash': range_investment_cash(start, end, cash_events) if basis == 'period' else None,
            'rangeTotalAssets': range_assets, 'retainedLiving': retained_living, 'earlierToPublished': mixed,
            'earlierTotalAssets': earlier_assets, 'movement': {
                **{name: measures[name] for name in ('balance', 'liabilities', 'wealth')}, 'investmentCash': investment,
            },
            'formulas': {'livingBalance': balance_formula, 'livingLiabilities': liability_formula,
                         'investmentCash': cash_formula, 'livingAssets': sum_titles(
                            [row['name'] for row in asset_accounts]
                            + [f"{item['name']} valuation × ownership share" for item in currency_assets]),
                         **({'earlierLivingAssets': sum_titles(
                             [earlier_balance['formula']] + [f"{item['name']} valuation × ownership share" for item in currency_assets])
                         } if earlier_assets else {}),
                         'plannedNet': f'({inflow}) − ({outflow})', 'planInflow': inflow, 'planOutflow': outflow},
            'living': {'balance': living_balances['balance'], 'assets': living_balances['balance'], 'totalAssets': asset_total,
                       'assetValuations': {**valuations, 'delta': valuation_delta},
                       'liabilities': living_balances['liabilities'], 'assetStatistics': measures['balance']['statistics'],
                       'liabilityStatistics': measures['liabilities']['statistics'],
                       'largest': {'name': biggest_living[2]['name'], 'date': biggest_living[0]['observedDate'],
                                   'amount': biggest_living[1]['amount'], 'type': biggest_living[2]['type']} if biggest_living else None},
            'investment': {'cashBalance': investment['closing'], 'lastCashChange': investment['delta'],
                           'lastCashDate': investment['endDate'], 'previousCashDate': investment['startDate'],
                           'lastCashRecordedAt': cash_events[-1][1] if cash_events else None,
                           'previousCashRecordedAt': cash_events[-2][1] if len(cash_events) > 1 and basis == 'record' else None,
                           'statistics': investment['statistics'], 'largest': {
                               'name': ledger['entries'][biggest_cash[2]]['description'], 'date': biggest_cash[0].isoformat(),
                               'amount': canonical_decimal(biggest_cash[3])} if biggest_cash else None},
        })
    return {'basis': basis, 'startDate': start.isoformat(), 'endDate': end.isoformat(),
            'planStartDate': review['startDate'], 'planEndDate': review['endDate'], 'currencies': items,
            'investmentStatus': 'blocked' if blocked else 'ready', 'performance': {'sharpe': None, 'treynor': None},
            'calculationVersion': 'overview-comparison-v1'}
