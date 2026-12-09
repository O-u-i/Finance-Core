"""Exact forecast reporting. No postings, balance observations or external cash flows."""
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from finance_core.ledger import decimal_add, decimal_sub, decimal_sum
from finance_core.models_v2 import MonthlyPlanV2, canonical_decimal


def due_in_month(plan: MonthlyPlanV2, month: date) -> date | None:
    start = date.fromisoformat(plan.start_date)
    elapsed = (month.year - start.year) * 12 + month.month - start.month
    if not plan.recurring_monthly:
        return start if elapsed == 0 else None
    if elapsed < 0 or elapsed % plan.repeat_every_months:
        return None
    due = month.replace(day=min(plan.day_of_month, monthrange(month.year, month.month)[1]))
    return due if due >= start else None


def next_plan_due(plan: MonthlyPlanV2, after: date) -> date | None:
    first = max(after, date.fromisoformat(plan.start_date))
    ordinal = first.year * 12 + first.month - 1
    last = min(date.max.year * 12 + 11, ordinal + plan.repeat_every_months)
    for value in range(ordinal, last + 1):
        due = due_in_month(plan, date(value // 12, value % 12 + 1, 1))
        if due and due > after:
            return due
    return None


def scheduled_occurrences(plans: list[MonthlyPlanV2], start: date, end: date) -> list[dict]:
    occurrences = []
    for month in months_between(start, end):
        first = date.fromisoformat(month + '-01')
        for plan in plans:
            due = due_in_month(plan, first)
            if due and start <= due <= end:
                occurrences.append({'planId': plan.id, 'dueDate': due.isoformat(), 'amount': plan.amount,
                                    'currency': plan.commodity_code, 'category': plan.category, 'kind': plan.kind})
    return occurrences


def monthly_plan_report(plans: list[MonthlyPlanV2], month: str) -> dict:
    first = date.fromisoformat(month + '-01')
    last = first.replace(day=monthrange(first.year, first.month)[1])
    return occurrence_report(month, scheduled_occurrences(plans, first, last))


def occurrence_totals(occurrences: list[dict], *, currencies=()) -> dict:
    def empty():
        return {'inflow': Decimal(0), 'outflow': Decimal(0), 'count': 0}

    categories = defaultdict(empty)
    by_currency = defaultdict(empty, {code: empty() for code in currencies})
    for item in occurrences:
        direction = 'inflow' if item['kind'] == 'income' else 'outflow'
        for group in (categories[(item['category'], item['currency'])], by_currency[item['currency']]):
            group[direction] = decimal_add(group[direction], Decimal(item['amount']))
            group['count'] += 1

    def totals(values):
        return {key: canonical_decimal(values[key]) for key in ('inflow', 'outflow')} | {
            'net': canonical_decimal(decimal_sub(values['inflow'], values['outflow'])), 'count': values['count']}

    return {'occurrences': sorted(occurrences, key=lambda row: (row['dueDate'], row['planId'])),
            'categories': [{'category': category, 'currency': currency, **totals(values)}
                           for (category, currency), values in sorted(categories.items())],
            'currencies': [{'currency': currency, **totals(values)} for currency, values in sorted(by_currency.items())]}


def occurrence_report(month: str, occurrences: list[dict]) -> dict:
    return {'month': month, 'basis': 'planned-only', 'shortMonthRule': 'last-valid-day', **occurrence_totals(occurrences)}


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
        occurrences.extend({**item, 'name': names[item['planId']]} for item in scheduled_occurrences(plans, first, last))
    return covered, used, occurrences


def plan_summary(covered: bool, versions: list[int], items: list[dict]) -> dict:
    if not covered:
        return {'covered': False, 'inflow': None, 'outflow': None, 'net': None, 'count': len(items), 'versions': versions}
    incoming = decimal_sum(Decimal(item['amount']) for item in items if item['kind'] == 'income')
    outgoing = decimal_sum(Decimal(item['amount']) for item in items if item['kind'] == 'expense')
    return {'covered': True, 'inflow': canonical_decimal(incoming), 'outflow': canonical_decimal(outgoing),
            'net': canonical_decimal(decimal_sub(incoming, outgoing)), 'count': len(items), 'versions': versions}
