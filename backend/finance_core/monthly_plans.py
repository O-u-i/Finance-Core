"""Exact forecast reporting. No postings, balance observations or external cash flows."""
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from finance_core.ledger import decimal_add, decimal_sub, decimal_sum
from finance_core.models_v2 import MonthlyPlanV2, canonical_decimal


def monthly_plan_report(plans: list[MonthlyPlanV2], month: str) -> dict:
    first = date.fromisoformat(month + '-01')
    occurrences = []
    for plan in plans:
        start = date.fromisoformat(plan.start_date)
        elapsed = (first.year - start.year) * 12 + first.month - start.month
        if plan.recurring_monthly and (elapsed < 0 or elapsed % plan.repeat_every_months):
            continue
        due = first.replace(day=min(plan.day_of_month, monthrange(first.year, first.month)[1])) if plan.recurring_monthly else start
        if due < start or due.isoformat()[:7] != month:
            continue
        occurrences.append({'planId': plan.id, 'dueDate': due.isoformat(), 'amount': plan.amount,
                            'currency': plan.commodity_code, 'category': plan.category, 'kind': plan.kind})
    return occurrence_report(month, occurrences)


def occurrence_report(month: str, occurrences: list[dict]) -> dict:
    categories = defaultdict(lambda: {'inflow': Decimal(0), 'outflow': Decimal(0), 'count': 0})
    currencies = defaultdict(lambda: {'inflow': Decimal(0), 'outflow': Decimal(0), 'count': 0})
    for item in occurrences:
        direction = 'inflow' if item['kind'] == 'income' else 'outflow'
        for group in (categories[(item['category'], item['currency'])], currencies[item['currency']]):
            group[direction] = decimal_add(group[direction], Decimal(item['amount']))
            group['count'] += 1

    def totals(values):
        return {key: canonical_decimal(values[key]) for key in ('inflow', 'outflow')} | {
            'net': canonical_decimal(decimal_sub(values['inflow'], values['outflow'])), 'count': values['count']}

    return {'month': month, 'basis': 'planned-only', 'shortMonthRule': 'last-valid-day',
            'occurrences': sorted(occurrences, key=lambda row: (row['dueDate'], row['planId'])),
            'categories': [{'category': category, 'currency': currency, **totals(values)}
                           for (category, currency), values in sorted(categories.items())],
            'currencies': [{'currency': currency, **totals(values)} for currency, values in sorted(currencies.items())]}


def months_between(start: date, end: date):
    ordinal = start.year * 12 + start.month - 1
    last = end.year * 12 + end.month - 1
    if last - ordinal > 1199:
        raise ValueError('The selected period may span at most 100 years.')
    while ordinal <= last:
        yield f'{ordinal // 12:04d}-{ordinal % 12 + 1:02d}'
        ordinal += 1


def versioned_plan_window(history: list, start: date, end: date) -> tuple[bool, list[int], list[dict]]:
    if start > end:
        return False, [], []
    # The highest version on an effective date replaces a same-day predecessor.
    versions = list({effective: (version, plans) for version, effective, plans in history}.items())
    covered = bool(versions and start >= versions[0][0])
    used, occurrences = [], []
    for index, (effective, (version, plans)) in enumerate(versions):
        first = max(start, effective)
        if first > end:
            break
        last = min(end, versions[index + 1][0] - timedelta(days=1)) if index + 1 < len(versions) else end
        if last < first:
            continue
        used.append(version)
        names = {item.id: item.name for item in plans}
        for month in months_between(first, last):
            for item in monthly_plan_report(plans, month)['occurrences']:
                if first.isoformat() <= item['dueDate'] <= last.isoformat():
                    occurrences.append({**item, 'name': names[item['planId']]})
    return covered, used, occurrences


def plan_summary(covered: bool, versions: list[int], items: list[dict]) -> dict:
    if not covered:
        return {'covered': False, 'inflow': None, 'outflow': None, 'net': None, 'count': len(items), 'versions': versions}
    incoming = decimal_sum(Decimal(item['amount']) for item in items if item['kind'] == 'income')
    outgoing = decimal_sum(Decimal(item['amount']) for item in items if item['kind'] == 'expense')
    return {'covered': True, 'inflow': canonical_decimal(incoming), 'outflow': canonical_decimal(outgoing),
            'net': canonical_decimal(decimal_sub(incoming, outgoing)), 'count': len(items), 'versions': versions}
