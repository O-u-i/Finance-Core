"""Exact, same-month replay of immutable cash-flow plan versions."""
from calendar import monthrange
from datetime import date
from decimal import Decimal
import json

from finance_core.ledger import decimal_add, decimal_sub
from finance_core.models_v2 import MonthlyPlanV2, canonical_decimal
from finance_core.monthly_plans import scheduled_occurrences


def version_trend(history: list[dict], month: str, currency: str | None = None,
                  dimension: str = 'total') -> dict:
    if dimension not in {'total', 'category', 'plan'}:
        raise ValueError('Choose total, category, or plan for the version trend.')
    start = date.fromisoformat(month + '-01')
    end = start.replace(day=monthrange(start.year, start.month)[1])
    snapshots = [[MonthlyPlanV2.model_validate(item) for item in json.loads(row['plans_json'])]
                 for row in history]
    currencies = sorted({plan.commodity_code for plans in snapshots for plan in plans})
    selected_currency = currency.strip().upper() if currency else (currencies[0] if currencies else None)
    if selected_currency and selected_currency not in currencies:
        raise ValueError('The selected currency is not present in cash-flow plan history.')

    version_rows = [{'version': row['version'], 'effectiveDate': row['effective_date']} for row in history]
    result = {'month': month, 'currencies': currencies, 'currency': selected_currency,
              'dimension': dimension, 'versions': version_rows, 'series': []}
    if selected_currency is None:
        return result

    first_seen: dict[str, int] = {}
    labels: dict[str, str] = {}
    plans_by_group: list[dict[str, str]] = []
    for index, plans in enumerate(snapshots):
        matching = [plan for plan in plans if plan.commodity_code == selected_currency]
        if dimension == 'total':
            groups = {'total': 'Total'} if matching else {}
            membership = {plan.id: 'total' for plan in matching}
        elif dimension == 'category':
            groups = {f'category:{plan.category}': plan.category or 'Uncategorized' for plan in matching}
            membership = {plan.id: f'category:{plan.category}' for plan in matching}
        else:
            groups = {f'plan:{plan.id}': plan.name for plan in matching}
            membership = {plan.id: f'plan:{plan.id}' for plan in matching}
        plans_by_group.append(membership)
        for group_id, label in groups.items():
            first_seen.setdefault(group_id, index)
            labels[group_id] = label

    accumulated: dict[str, tuple[list[str | None], list[str | None], list[str | None]]] = {
        group_id: ([], [], []) for group_id in first_seen
    }
    for index, plans in enumerate(snapshots):
        membership = plans_by_group[index]
        incoming: dict[str, Decimal] = {}
        outgoing: dict[str, Decimal] = {}
        occurrences = scheduled_occurrences(plans, start, end)
        for item in occurrences:
            if item['currency'] != selected_currency:
                continue
            group_id = membership.get(item['planId'])
            if group_id is None:
                continue
            target = incoming if item['kind'] == 'income' else outgoing
            target[group_id] = decimal_add(target.get(group_id, Decimal(0)), Decimal(item['amount']))
        for group_id, (inflows, outflows, nets) in accumulated.items():
            if index < first_seen[group_id]:
                inflows.append(None)
                outflows.append(None)
                nets.append(None)
                continue
            inflow = incoming.get(group_id, Decimal(0))
            outflow = outgoing.get(group_id, Decimal(0))
            inflows.append(canonical_decimal(inflow))
            outflows.append(canonical_decimal(outflow))
            nets.append(canonical_decimal(decimal_sub(inflow, outflow)))

    result['series'] = [{'id': group_id, 'name': labels[group_id], 'inflow': values[0],
                         'outflow': values[1], 'net': values[2]}
                        for group_id, values in sorted(accumulated.items())]
    return result
