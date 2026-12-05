"""Deterministic Living comparisons using complete published observations."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from finance_core.balance_movement import movement
from finance_core.earlier_living import earlier_for_window
from finance_core.ledger import decimal_add, decimal_mul, decimal_sub, decimal_sum, quantize_ratio
from finance_core.models_v2 import canonical_decimal
from finance_core.monthly_plans import months_between, plan_summary, versioned_plan_window
from finance_core.personal_finance import active_in, effective_date


DEFAULT_THRESHOLDS = {'version': 0, 'effectiveDate': None, 'volatilityPercent': '10', 'cashErrorPercent': '10'}


def scope_accounts(accounts: list, assets: list, owner: str | None, day: date) -> list[dict]:
    month = day.isoformat()[:7]
    linked = {asset.get('linkedAccountId') for asset in assets if asset['ownerPartyId'] == owner
              and effective_date(asset['purchasedDate']) <= day
              and (not asset.get('disposedMonth') or month <= asset['disposedMonth'])}
    return sorted((
        {'accountId': item['id'], 'code': item['code'], 'name': item['name'], 'currency': item['allowedCommodityCodes'][0],
         'type': item['type'], 'linked': item['id'] in linked,
         'cash': item['type'] == 'asset' and item['subtype'].strip().casefold() == 'cash' and item['id'] not in linked,
         'classified': bool(item.get('classificationConfirmed') and (item['status'] == 'active' or item.get('endMonth')))}
        for item in accounts if owner and item['segment'] == 'living' and item.get('ownerPartyId') == owner and active_in(item, month)
    ), key=lambda item: item['accountId'])


def currency_scope(record: dict, currency: str) -> tuple:
    return tuple(sorted((item['accountId'], item['type'], item['cash'], item['linked'])
                        for item in record['scope'] if item['currency'] == currency))


def balance_point(record: dict, currency: str, measure: str) -> tuple:
    scope = currency_scope(record, currency)
    amounts = {row['accountId']: Decimal(row['amount']) for row in record['balances']}
    terms = []
    for account, kind, _, linked in scope:
        if kind == 'asset' and (measure == 'wealth' or (measure == 'balance' and not linked)):
            terms.append(amounts[account])
        if kind == 'liability' and measure in {'liabilities', 'wealth'}:
            terms.append(amounts[account] if measure == 'liabilities' else amounts[account].copy_negate())
    return date.fromisoformat(record['observedDate']), scope, decimal_sum(terms) if scope else None


def cash_scope(opening: dict, closing: dict) -> dict:
    return {item['accountId']: item['currency'] for item in closing['scope']
            if item['cash'] and currency_scope(opening, item['currency']) == currency_scope(closing, item['currency'])}


def check_transactions(opening: dict, closing: dict, transactions: list[dict], *, prefilling: bool = False) -> None:
    accounts = cash_scope(opening, closing)
    references, ties = set(), defaultdict(list)
    for item in transactions:
        key = (item['accountId'], item['reference'].casefold())
        if (item['accountId'] not in accounts or accounts[item['accountId']] != item['currency']
                or not opening['observedDate'] < item['date'] <= closing['observedDate']):
            raise ValueError('Each cash transaction must match a comparable Living cash account, currency and window (opening, closing].')
        if key in references:
            raise ValueError('A statement reference can only be used once for the same cash account.')
        references.add(key)
        if prefilling and not item['unplanned']:
            raise ValueError('Balance drafts accept only explicitly unplanned income or expense transactions.')
        if item.get('link') and item['kind'] in {'internal-transfer', 'fx'}:
            ties[(item['kind'], item['link'])].append(item)

    for (kind, _), pair in ties.items():
        if (len(pair) != 2 or {item['direction'] for item in pair} != {'in', 'out'}
                or len({item['accountId'] for item in pair}) != 2
                or len({item['date'] for item in pair}) != 1):
            raise ValueError('Link two opposing cash legs from distinct accounts on the same date.')
        if kind == 'internal-transfer' and (pair[0]['currency'] != pair[1]['currency'] or pair[0]['amount'] != pair[1]['amount']):
            raise ValueError('Internal Living transfer legs must have equal amounts and the same currency.')
        if kind == 'fx' and pair[0]['currency'] == pair[1]['currency']:
            raise ValueError('FX legs require distinct currencies.')


def cash_changes(opening: dict, closing: dict, accounts: dict) -> dict:
    before = {row['accountId']: Decimal(row['amount']) for row in opening['balances']}
    after = {row['accountId']: Decimal(row['amount']) for row in closing['balances']}
    return {account: decimal_sub(after[account], before[account]) for account in accounts}


def signed_cash(item: dict) -> Decimal:
    amount = Decimal(item['amount'])
    return amount if item['direction'] == 'in' else amount.copy_negate()


def cash_mismatches(opening: dict, closing: dict, transactions: list[dict]) -> set[str]:
    accounts = cash_scope(opening, closing)
    changes = cash_changes(opening, closing, accounts)
    net = defaultdict(Decimal)
    for item in transactions:
        key = item['accountId']
        net[key] = decimal_add(net[key], signed_cash(item))
    return {code for account, code in accounts.items() if changes[account] != net[account]}


def percent_and_warning(numerator: Decimal, denominator: Decimal, threshold: str) -> tuple[str | None, bool]:
    if not denominator:
        return (None, True) if numerator else ('0', False)
    scaled = decimal_mul(numerator, Decimal(100))
    # The rounded percentage is presentation only. The inequality uses exact amounts.
    return canonical_decimal(quantize_ratio(scaled, denominator, 6)), scaled > decimal_mul(Decimal(threshold), denominator)


def plan_error(actual_net: Decimal, unplanned_net: Decimal, plan: dict, threshold: str) -> dict:
    planned = Decimal(plan['net'])
    gross = decimal_add(Decimal(plan['inflow']), Decimal(plan['outflow']))
    error = decimal_sub(actual_net, planned)
    adjusted = decimal_sub(error, unplanned_net)
    percent, warning = percent_and_warning(adjusted.copy_abs(), gross, threshold)
    return {'plannedNet': canonical_decimal(planned), 'netError': canonical_decimal(error),
            'adjustedNetError': canonical_decimal(adjusted), 'errorPercent': percent,
            'warning': warning, 'zeroPlan': not gross}


def comparison_records(records: list[dict], wealth: dict) -> list[dict]:
    if wealth['coverage'] != 'exact':
        return []
    return [item for item in records if wealth['startDate'] <= item['observedDate'] <= wealth['endDate']]


def balance_cash_check(window: list[dict], invalid_bridges: dict, currency: str, plan: dict, threshold: str) -> dict | None:
    """Screen recorded cash changes before a complete statement is available."""
    if len(window) < 2:
        return None
    changes, excluded, unplanned = [], [], []
    for opening, closing in zip(window, window[1:]):
        accounts = {account: code for account, code in cash_scope(opening, closing).items() if code == currency}
        if not accounts:
            return None
        changes.extend(cash_changes(opening, closing, accounts).values())
        explained = closing.get('balanceExplanations')
        if explained and explained['openingRecordId'] == opening['id']:
            uncovered = currency in invalid_bridges.get(closing['id'], set())
            if not uncovered:
                excluded.extend(signed_cash(item) for item in explained['adjustments'] if item['currency'] == currency)
            unplanned.extend(signed_cash(item) for item in closing['exceptions'] if item['currency'] == currency)

    observed, excluded_net, unplanned_net = map(decimal_sum, (changes, excluded, unplanned))
    result = {'cashDelta': canonical_decimal(observed), 'excludedNet': canonical_decimal(excluded_net),
              'unplannedNet': canonical_decimal(unplanned_net)}
    if plan['covered']:
        error = plan_error(decimal_sub(observed, excluded_net), unplanned_net, plan, threshold)
        result.update({key: value for key, value in error.items() if key != 'netError'})
    return result


def compare_cash(records: list[dict], reviews: dict, invalid_bridges: dict, currency: str,
                 wealth: dict, plan: dict, threshold: str) -> dict:
    window = comparison_records(records, wealth)
    if len(window) < 2 or not any(code == currency for code in cash_scope(window[0], window[-1]).values()):
        return {'status': 'incomplete'}

    end_dates = [item['observedDate'] for item in window[1:]]
    missing, failures, rows = [], [], []
    for opening, closing in zip(window, window[1:]):
        evidence = reviews.get(closing['id'])
        if not evidence or evidence['openingRecordId'] != opening['id']:
            missing.append(closing['observedDate'])
            continue
        elif (currency in cash_mismatches(opening, closing, evidence['transactions'])
              or currency in invalid_bridges.get(evidence['id'], set())):
            failures.append(closing['observedDate'])
            continue
        rows.extend(item for item in evidence['transactions'] if item['currency'] == currency)
    if failures or missing:
        return {'status': 'unreconciled' if failures else 'incomplete',
                'missingEndDates': missing, 'unreconciledEndDates': failures, 'windowEndDates': end_dates}

    def total(kind: str, unplanned: bool = False) -> Decimal:
        return decimal_sum(Decimal(item['amount']) for item in rows if item['kind'] == kind and (not unplanned or item['unplanned']))

    incoming, outgoing = total('income'), total('expense')
    exceptions, exception_income = total('expense', True), total('income', True)
    net = decimal_sub(incoming, outgoing)
    actuals = {'actualInflow': incoming, 'actualOutflow': outgoing, 'actualNet': net,
               'exceptionOutflow': exceptions, 'exceptionInflow': exception_income}
    if not plan['covered']:
        return {'status': 'no-plan-history', 'windowEndDates': end_dates, **{key: canonical_decimal(value) for key, value in actuals.items()}}
    return {'status': 'ready', 'windowEndDates': end_dates,
            **{key: canonical_decimal(value) for key, value in actuals.items()},
            'otherWealthMovement': canonical_decimal(decimal_sub(Decimal(wealth['delta']), net)),
            **plan_error(net, decimal_sub(exception_income, exceptions), plan, threshold)}


def living_review(start: date, end: date, basis: str, records: list[dict], current_scope: list,
                  reviews: dict, invalid_bridges: dict, plan_versions: list, threshold_versions: list,
                  *, earlier: dict | None = None) -> dict:
    if start > end:
        raise ValueError('Start date must not be after end date.')
    list(months_between(start, end))  # Bound the selected period before generating schedules.
    latest = records[-1] if records else None
    end_text = end.isoformat()
    available = [record for record in records if record['observedDate'] <= end_text]
    target = available[-1] if available else None
    if basis == 'record':
        end = date.fromisoformat(target['observedDate']) if target else end
        start = min(end, date.fromisoformat(available[-2]['observedDate']) + timedelta(days=1)) if len(available) >= 2 else end
    has_window = basis == 'period' or len(available) > 1
    covered, versions, occurrences = versioned_plan_window(plan_versions, start, end) if has_window else (False, [], [])
    earlier = earlier or {}
    currencies = {item['currency'] for item in current_scope} | earlier.keys()
    # Include an opening currency that disappears mid-window as an explicit coverage gap.
    active = [record for record in available if record['observedDate'] >= start.isoformat()]
    prior = next((record for record in reversed(available) if record['observedDate'] < start.isoformat()), None)
    for record in active + ([prior] if prior else []):
        currencies.update(item['currency'] for item in record['scope'])
    currencies.update(item['currency'] for item in occurrences)
    by_currency = defaultdict(list)
    for item in occurrences:
        by_currency[item['currency']].append(item)

    rows = []
    threshold = threshold_versions[-1] if threshold_versions else DEFAULT_THRESHOLDS
    for currency in sorted(currencies):
        measures = {name: movement(start, end, basis, [balance_point(item, currency, name) for item in available],
                                   volatility_threshold=threshold['volatilityPercent'] if name == 'wealth' else None)
                    for name in ('balance', 'liabilities', 'wealth')}
        wealth = measures['wealth']
        volatility_percent = wealth.pop('volatilityPercent')
        wealth_warning = wealth.pop('volatilityWarning')
        wealth_percent, zero_opening = None, False
        if wealth['delta'] is not None:
            initial = Decimal(wealth['opening']).copy_abs()
            change = Decimal(wealth['delta'])
            if initial:
                wealth_percent = canonical_decimal(quantize_ratio(decimal_mul(change, Decimal(100)), initial, 6))
            elif not change:
                wealth_percent = '0'
            zero_opening = not initial
        plan = plan_summary(covered, versions, by_currency[currency])
        cash = compare_cash(available, reviews, invalid_bridges, currency, wealth, plan, threshold['cashErrorPercent'])
        balance_check = balance_cash_check(comparison_records(available, wealth), invalid_bridges, currency, plan, threshold['cashErrorPercent'])
        wealth_plan_gap = canonical_decimal(decimal_sub(Decimal(wealth['delta']), Decimal(plan['net']))) if (
            wealth['coverage'] == 'exact' and plan['covered']) else None
        rows.append({'currency': currency, **measures, 'wealthPercent': wealth_percent, 'wealthWarning': wealth_warning,
                     'volatilityPercent': volatility_percent, 'wealthPlanGap': wealth_plan_gap,
                     'zeroOpeningWealth': zero_opening, 'thresholds': threshold, 'plan': plan, 'cash': cash,
                     'balanceCashCheck': balance_check,
                     'earlierLiving': earlier_for_window(earlier.get(currency, {}), measures, start, basis)})
    return {'basis': basis, 'startDate': start.isoformat(), 'endDate': end.isoformat(), 'currencies': rows,
            'latestRecordDate': latest['observedDate'] if latest else None,
            'latestThresholds': threshold,
            'externalCompleteness': 'unknown'}
