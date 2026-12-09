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
from finance_core.overview import living_inputs, sum_titles, total_assets
from finance_core.overview_history import account_history
from finance_core.personal_finance import effective_date, ledger_at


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
    records_by_date = {item['observedDate']: item for item in records}
    plan_start, plan_end = (date.fromisoformat(review[key]) for key in ('startDate', 'endDate'))
    covered, used, occurrences = versioned_plan_window(versions, plan_start, plan_end) if basis == 'period' or len(records) > 1 else (False, [], [])
    currencies = set(living) | set(events)
    for account in eligible.values():
        currencies.update(set(account['allowedCommodityCodes']) & currency_codes)
    assets = [item for item in state['assets'] if item['ownerPartyId'] == owner and effective_date(item['purchasedDate']) <= end
              and (not item.get('disposedMonth') or item['disposedMonth'] >= end.isoformat()[:7])]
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
        asset_total = total_assets(currency, asset_inputs, currency_assets, state, end)
        earlier_readout = measures.get('earlierLiving')
        available_earlier = earlier.get(currency, {})
        retained_living = {
            name: pair for name, pair in available_earlier.items()
            if name not in (earlier_readout or {}) and pair['closing']['knownSubtotal'] is not None
        } or None
        mixed = mixed_changes.get(currency)
        earlier_balance = (earlier_readout or {}).get('balance')
        earlier_assets = total_assets(currency, earlier_balance['closing'], currency_assets, state, end) if (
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
        chart_history = compatible_chart_history(earlier_start, plot_end, currency, earlier_readout,
                                                 earlier_balances, state, ledger, blocked, chart_records, cash_records)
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
            'currency': currency, 'history': history, 'chartHistory': chart_history, 'plans': plan, 'earlierLiving': earlier_readout,
            'retainedLiving': retained_living, 'earlierToPublished': mixed,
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
