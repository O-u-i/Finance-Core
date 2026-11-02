"""Read-only, currency-separated calculations for the standalone Overview."""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from finance_core.ledger import decimal_add, decimal_mul, decimal_sub, decimal_sum, quantize, quantize_ratio
from finance_core.models_v2 import canonical_decimal
from finance_core.monthly_plans import monthly_plan_report
from finance_core.personal_finance import active_in, effective_date, ledger_at, month_end
from finance_core.recorded_balances import balance_order
from finance_core.overview_history import account_history


def sample_statistics(values: list[Decimal]) -> dict:
    """Round exact rational results with guard places beyond the input precision."""
    count = len(values)
    if not count:
        return {'count': 0, 'sum': None, 'mean': None, 'sampleVariance': None}
    total = decimal_sum(values)
    input_scale = max(0, *(-value.as_tuple().exponent for value in values))
    mean = quantize_ratio(total, Decimal(count), input_scale + 8)
    variance = None
    if count > 1:
        squares = decimal_sum(decimal_mul(value, value) for value in values)
        numerator = decimal_sub(decimal_mul(Decimal(count), squares), decimal_mul(total, total))
        variance = canonical_decimal(quantize_ratio(numerator, Decimal(count * (count - 1)), 2 * input_scale + 8))
    return {'count': count, 'sum': canonical_decimal(total), 'mean': canonical_decimal(mean), 'sampleVariance': variance}


def _months(start: date, end: date):
    ordinal = start.year * 12 + start.month - 1
    last = end.year * 12 + end.month - 1
    if last - ordinal > 1199:
        raise ValueError('The selected period may span at most 100 years.')
    while ordinal <= last:
        yield f'{ordinal // 12:04d}-{ordinal % 12 + 1:02d}'
        ordinal += 1


def sum_titles(names) -> str:
    return ' + '.join(names) or '∅'


def balance_group(group: list, unresolved: int = 0) -> dict:
    known = [(account, current, previous) for account, current, previous in group
             if account.get('classificationConfirmed', True) and current and current['confirmed']]
    unresolved += sum(account.get('status') == 'inactive' and not account.get('endMonth') for account, _, _ in group)
    complete = bool(group) and len(known) == len(group) and not unresolved
    latest = max(known, key=lambda item: balance_order(item[1])) if known else None
    priors = [previous for _, _, previous in group]
    comparable = complete and all(item and item['confirmed'] for item in priors)
    previous = max((item for item in priors if item), key=balance_order, default=None)
    current_sum = decimal_sum(Decimal(item[1]['amount']) for item in known) if known else None
    delta = decimal_sub(current_sum, decimal_sum(Decimal(item['amount']) for item in priors)) if comparable else None
    return {
        'knownSubtotal': canonical_decimal(current_sum) if current_sum is not None else None,
        'complete': complete, 'knownAccounts': len(known), 'accounts': len(group), 'unresolvedAccounts': unresolved,
        'earliestDate': min(item[1]['observedDate'] for item in known) if known else None,
        'lastDate': latest[1]['observedDate'] if latest else None,
        'lastRecordedAt': latest[1]['recordedAt'] if latest else None,
        'previousDate': previous['observedDate'] if previous else None,
        'previousRecordedAt': previous['recordedAt'] if previous else None,
        'lastChange': canonical_decimal(delta) if delta is not None else None,
    }


def total_assets(currency: str, balance: dict, assets: list, state: dict, end: date) -> dict:
    # Monthly valuations become eligible only at month end, never earlier in that month.
    observations = state.get('observations', [])
    replaced = {item['supersedes'] for item in observations if item.get('supersedes')}
    valuations = [item for item in observations if item['id'] not in replaced and item['kind'] == 'valuation'
                  and month_end(item['month']) <= end]
    known, months, missing = [], [], 0
    owner = (state.get('settings') or {}).get('reportingPartyId')
    scale = next(item['scale'] for item in state['commodities'] if item['code'] == currency)
    for asset in assets:
        current = max((item for item in valuations if item['subjectId'] == asset['id']),
                      key=lambda item: (item['month'], item.get('recordedAt', ''), item['id']), default=None)
        if not owner or not asset.get('ownerPartyId') or not current or not current['confirmed']:
            missing += 1
            continue
        known.append(quantize(decimal_mul(Decimal(current['amount']), Decimal(asset['ownershipShare'])), scale))
        months.append(current['month'])
    amount = balance['knownSubtotal']
    values = ([Decimal(amount)] if amount is not None else []) + known
    balance_complete = balance['complete'] or (balance['accounts'] == 0 and balance['unresolvedAccounts'] == 0)
    return {'knownSubtotal': canonical_decimal(decimal_sum(values)) if values else None,
            'complete': balance_complete and not missing and bool(values),
            'missingValuations': missing, 'valuationMonths': sorted(set(months))}


def overview(start: date, end: date, state: dict, balances: list[dict], plans: list) -> dict:
    if start > end:
        raise ValueError('Start date must not be after end date.')
    months = list(_months(start, end))
    plan_names = {item.id: item.name for item in plans}
    start_text, end_text = start.isoformat(), end.isoformat()
    currencies = {item['code'] for item in state['commodities'] if item['kind'] == 'currency'}
    rows = defaultdict(lambda: {
        'planInflow': Decimal(0), 'planOutflow': Decimal(0), 'planCount': 0,
        'livingRecords': [], 'livingAccounts': [], 'investmentRecords': [],
        'unresolvedEnded': {'asset': 0, 'liability': 0},
        'planInflowTitles': [], 'planOutflowTitles': [],
    })

    for month in months:
        for item in monthly_plan_report(plans, month)['occurrences']:
            if start_text <= item['dueDate'] <= end_text:
                row = rows[item['currency']]
                key = 'planInflow' if item['kind'] == 'income' else 'planOutflow'
                row[key] = decimal_add(row[key], Decimal(item['amount']))
                row[key + 'Titles'].append(plan_names[item['planId']])
                row['planCount'] += 1

    replaced = {item['supersedes'] for item in balances if item.get('supersedes')}
    valid_balances = [item for item in balances if item['id'] not in replaced and item.get('observedDate')
                      and item['observedDate'] <= end_text]
    accounts = {item['id']: item for item in state['accounts']}
    owner = (state.get('settings') or {}).get('reportingPartyId')
    active_assets = [item for item in state.get('assets', []) if effective_date(item['purchasedDate']) <= end
                     and (not item.get('disposedMonth') or item['disposedMonth'] >= end_text[:7])
                     and (not owner or not item.get('ownerPartyId') or item['ownerPartyId'] == owner)]
    linked = {item['linkedAccountId'] for item in active_assets if item.get('linkedAccountId')}
    for account in accounts.values():
        if account['segment'] != 'living':
            continue
        if owner and account.get('ownerPartyId') and account['ownerPartyId'] != owner:
            continue
        if owner and not account.get('ownerPartyId'):
            account = {**account, 'classificationConfirmed': False}
        for currency in account['allowedCommodityCodes']:
            if currency not in currencies:
                continue
            records = sorted((item for item in valid_balances
                              if item['subjectId'] == account['id'] and item['currency'] == currency), key=balance_order)
            if not active_in(account, end_text[:7]):
                if account.get('endMonth') and account['endMonth'] < end_text[:7]:
                    successor = any(item.get('successorOf') == account['id'] and currency in item['allowedCommodityCodes']
                                    and active_in(item, end_text[:7]) for item in accounts.values())
                    final = records[-1] if records else None
                    settled = bool(final and final['observedDate'][:7] == account['endMonth']
                                   and final['confirmed'] and Decimal(final['amount']) == 0)
                    if not successor and not settled:
                        rows[currency]['unresolvedEnded'][account['type']] += 1
                continue
            latest = records[-1] if records else None
            previous = records[-2] if len(records) > 1 else None
            rows[currency]['livingAccounts'].append((account, latest, previous))
    for item in valid_balances:
        account = accounts.get(item['subjectId'])
        if account and account['segment'] == 'living' and account.get('classificationConfirmed', True) and (not owner or account.get('ownerPartyId') == owner) and item['confirmed'] and start_text <= item['observedDate']:
            rows[item['currency']]['livingRecords'].append((item, account))

    ledger, issues = ledger_at(state, end)
    blocked_codes = {'INVALID_POSTED_DATE', 'UNREGISTERED_ACCOUNT', 'POSTING_SOURCE_CONFLICT'}
    ledger_blocked = any(item['code'] in blocked_codes for item in issues) or any(
        item['segment'] == 'investment' and not item.get('classificationConfirmed', True) for item in accounts.values()
    )
    posted = []
    for entry in state['entries']:
        try:
            entry_date = effective_date(entry['date'])
        except (ValueError, TypeError):
            continue
        if start <= entry_date <= end:
            posted.append(entry)
    posting_by_entry = defaultdict(list)
    for item in state['postings']:
        posting_by_entry[item['entry_id']].append(item)
    for entry in posted:
        currency = entry['balancing_commodity_code']
        amount = decimal_sum(Decimal(item['valuation_amount']) for item in posting_by_entry[entry['id']] if item['side'] == 'debit')
        rows[currency]['investmentRecords'].append((entry, amount))

    cash = defaultdict(Decimal)
    for (account_id, currency), amount in ledger['balances'].items():
        account = accounts[account_id]
        if account['segment'] == 'investment' and account['type'] == 'asset' and account['subtype'].lower() == 'cash' and currency in currencies:
            cash[currency] = decimal_add(cash[currency], amount)
            rows[currency]
    cash_events = defaultdict(list)
    for entry_id, amounts in ledger['cashByEntry'].items():
        entry = ledger['entries'][entry_id]
        for currency, amount in amounts.items():
            if currency in currencies:
                cash_events[currency].append((ledger['dates'][entry_id], entry['posted_at'], entry_id, amount))

    output = []
    for asset in active_assets:
        rows[asset['currency']]
    for currency, row in sorted(rows.items()):
        groups = {}
        for kind in ('asset', 'liability'):
            group = [(account, current, previous) for account, current, previous in row['livingAccounts'] if account['type'] == kind]
            groups[kind] = balance_group(group, row['unresolvedEnded'][kind])
        balance_accounts = [item for item in row['livingAccounts'] if item[0]['type'] == 'asset' and item[0]['id'] not in linked]
        balance = balance_group(balance_accounts, row['unresolvedEnded']['asset'])
        assets = [item for item in active_assets if item['currency'] == currency]
        asset_total = total_assets(currency, balance, assets, state, end)
        living = row['livingRecords']
        living_max = max(living, key=lambda item: (Decimal(item[0]['amount']), balance_order(item[0]))) if living else None
        investment = row['investmentRecords']
        investment_max = max(investment, key=lambda item: (item[1], item[0]['date'], item[0]['id'])) if investment and not ledger_blocked else None
        events = sorted(cash_events[currency])
        last_event = events[-1] if events else None
        balance_titles = [item[0]['name'] for item in balance_accounts]
        liability_titles = [item[0]['name'] for item in row['livingAccounts'] if item[0]['type'] == 'liability']
        cash_titles = [item['name'] for item in accounts.values() if item['segment'] == 'investment' and item['type'] == 'asset'
                       and item['subtype'].lower() == 'cash' and currency in item['allowedCommodityCodes']]
        balance_formula = sum_titles(balance_titles)
        cash_formula = sum_titles(cash_titles)
        formulas = {
            'livingBalance': balance_formula,
            'livingAssets': sum_titles(balance_titles + [f"{item['name']} valuation × ownership share" for item in assets]),
            'livingLiabilities': sum_titles(liability_titles),
            'livingBalanceDelta': f"({sum_titles(name + ' latest' for name in balance_titles)}) − ({sum_titles(name + ' previous' for name in balance_titles)})",
            'livingLiabilitiesDelta': f"({sum_titles(name + ' latest' for name in liability_titles)}) − ({sum_titles(name + ' previous' for name in liability_titles)})",
            'investmentCash': cash_formula,
            'investmentCashDelta': f'({cash_formula}) after latest cash entry − ({cash_formula}) before latest cash entry',
            'planInflow': sum_titles(row['planInflowTitles']), 'planOutflow': sum_titles(row['planOutflowTitles']),
            'plannedNet': f"({sum_titles(row['planInflowTitles'])}) − ({sum_titles(row['planOutflowTitles'])})",
        }
        for key, titles in [('livingAsset', [item[1]['name'] for item in living if item[1]['type'] == 'asset']),
                            ('livingLiability', [item[1]['name'] for item in living if item[1]['type'] == 'liability']),
                            ('investment', [item[0]['description'] for item in investment])]:
            formulas[key + 'Sum'] = sum_titles(titles)
            formulas[key + 'Mean'] = f'({sum_titles(titles)}) / n'
            formulas[key + 'Variance'] = f"({sum_titles(f'({name} − μ)²' for name in titles)}) / (n − 1)"
        history = account_history(start, end, currency, row['livingAccounts'], valid_balances, state, ledger,
                                  ledger_blocked, linked, row['unresolvedEnded'])
        output.append({
            'currency': currency,
            'formulas': formulas, 'history': history,
            'plans': {'inflow': canonical_decimal(row['planInflow']), 'outflow': canonical_decimal(row['planOutflow']),
                      'net': canonical_decimal(decimal_sub(row['planInflow'], row['planOutflow'])), 'count': row['planCount'],
                      'previousChange': None},
            'living': {'assets': groups['asset'], 'balance': balance, 'totalAssets': asset_total, 'liabilities': groups['liability'],
                       'assetStatistics': sample_statistics([Decimal(item[0]['amount']) for item in living if item[1]['type'] == 'asset']),
                       'liabilityStatistics': sample_statistics([Decimal(item[0]['amount']) for item in living if item[1]['type'] == 'liability']),
                       'largest': ({'name': living_max[1]['name'], 'date': living_max[0]['observedDate'],
                                    'amount': living_max[0]['amount'], 'type': living_max[1]['type']}
                                   if living_max else None)},
            'investment': {'cashBalance': canonical_decimal(cash[currency]) if currency in cash and not ledger_blocked else None,
                           'lastCashDate': last_event[0].isoformat() if last_event and not ledger_blocked else None,
                           'lastCashRecordedAt': last_event[1] if last_event and not ledger_blocked else None,
                           'previousCashDate': events[-2][0].isoformat() if len(events) > 1 and not ledger_blocked else None,
                           'previousCashRecordedAt': events[-2][1] if len(events) > 1 and not ledger_blocked else None,
                           'lastCashChange': canonical_decimal(last_event[3]) if len(events) > 1 and not ledger_blocked else None,
                           'statistics': sample_statistics([item[1] for item in investment]) if not ledger_blocked else None,
                           'largest': ({'name': investment_max[0]['description'], 'date': investment_max[0]['date'],
                                        'amount': canonical_decimal(investment_max[1])} if investment_max else None)},
        })
    return {'startDate': start_text, 'endDate': end_text, 'currencies': output,
            'investmentStatus': 'blocked' if ledger_blocked else 'ready',
            'performance': {'sharpe': None, 'treynor': None},
            'calculationVersion': 'overview-v1'}
