"""Exact per-currency account series for the owner-only Overview.

Living points are last-observed balances, carried forward explicitly, not
interpolated valuations. Investment points replay posted cash units only.
"""
from datetime import date
from decimal import Decimal

from finance_core.ledger import decimal_add, decimal_mul, decimal_sub, decimal_sum, quantize_ratio
from finance_core.models_v2 import canonical_decimal
from finance_core.personal_finance import active_in
from finance_core.recorded_balances import balance_order


def account_history(start: date, end: date, currency: str, living: list, balances: list,
                    state: dict, ledger: dict, blocked: bool, linked: set, unresolved: dict) -> dict:
    dates = {start.isoformat(), end.isoformat()}
    records = {}
    for account, _, _ in living:
        rows = sorted((item for item in balances if item['subjectId'] == account['id'] and item['currency'] == currency),
                      key=balance_order)
        records[account['id']] = rows
        dates.update(item['observedDate'] for item in rows if start.isoformat() <= item['observedDate'])
    cash_accounts = [item for item in state['accounts'] if item['segment'] == 'investment' and item['type'] == 'asset'
                     and item['subtype'].lower() == 'cash' and currency in item['allowedCommodityCodes']]
    events = {item['id']: [] for item in cash_accounts}
    for posting in state['postings']:
        if posting['account_id'] not in events or posting['commodity_code'] != currency or posting['entry_id'] not in ledger['entries']:
            continue
        day = ledger['dates'][posting['entry_id']].isoformat()
        amount = Decimal(posting['units'])
        signed = amount if posting['side'] == 'debit' else decimal_sub(Decimal(0), amount)
        events[posting['account_id']].append((day, signed))
        if start.isoformat() <= day:
            dates.add(day)
    dates = sorted(dates)
    cash_recorded = any(events.values())
    series = []
    for account, _, _ in living:
        points, cursor, current = [], 0, None
        rows = records[account['id']]
        for day in dates:
            while cursor < len(rows) and rows[cursor]['observedDate'] <= day:
                current = rows[cursor]
                cursor += 1
            known = (current and current['confirmed'] and account.get('classificationConfirmed', True)
                     and active_in(account, day[:7]) and not (account.get('status') == 'inactive' and not account.get('endMonth')))
            points.append(current['amount'] if known else None)
        category = 'living-liability' if account['type'] == 'liability' else 'living-balance'
        # A linked account is a duplicate representation of a separately valued asset.
        if account['id'] not in linked:
            series.append({'id': 'living:' + account['id'], 'name': account['name'], 'segment': 'living',
                           'category': category, 'kind': 'account', 'points': points, 'formula': account['name']})
    for account in cash_accounts:
        values = sorted(events[account['id']], key=lambda item: item[0])
        points, cursor, current = [], 0, Decimal(0)
        for day in dates:
            while cursor < len(values) and values[cursor][0] <= day:
                current = decimal_add(current, values[cursor][1])
                cursor += 1
            points.append(canonical_decimal(current) if cash_recorded and not blocked else None)
        series.append({'id': 'investment:' + account['id'], 'name': account['name'], 'segment': 'investment',
                       'category': 'investment-cash', 'kind': 'account', 'points': points, 'formula': account['name']})
    totals = []
    for category, name in [('living-balance', 'Living balance'), ('living-liability', 'Living liabilities'),
                           ('investment-cash', 'Investment cash')]:
        members = [item for item in series if item['category'] == category]
        if not members:
            continue
        gap = unresolved['liability' if category == 'living-liability' else 'asset'] if category.startswith('living') else 0
        points = []
        for index in range(len(dates)):
            values = [item['points'][index] for item in members]
            points.append(canonical_decimal(decimal_sum(Decimal(value) for value in values))
                          if not gap and all(value is not None for value in values) else None)
        totals.append({'id': category + ':total', 'name': name, 'segment': members[0]['segment'],
                       'category': category, 'kind': 'total', 'points': points,
                       'formula': ' + '.join(item['name'] for item in members)})
        # Percentage is only meaningful for complete, nonnegative parts of a positive whole.
        last_values = [item['points'][-1] for item in members]
        whole = points[-1]
        percentages_known = whole is not None and Decimal(whole) > 0 and all(Decimal(value) >= 0 for value in last_values)
        for item in members:
            amount = item['points'][-1]
            item['sharePercent'] = canonical_decimal(quantize_ratio(decimal_mul(Decimal(amount), Decimal(100)), Decimal(whole), 2)) if percentages_known else None
    return {'dates': dates, 'series': totals + series, 'basis': 'last-observed-living-and-posted-investment-cash'}
