"""Comparable balance changes and exact Decimal statistics."""
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from statistics import variance

from finance_core.ledger import decimal_mul, decimal_sub, decimal_sum, quantize, quantize_ratio
from finance_core.models_v2 import canonical_decimal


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


def relative_volatility(changes: list[Decimal], opening: Decimal, threshold: str) -> tuple[str | None, bool]:
    if len(changes) < 2:
        return None, False
    squared = variance(map(Fraction, changes))
    if not opening:
        return (None, True) if squared else ('0', False)
    percent_squared = squared * 10000 / Fraction(opening) ** 2
    percent = (Decimal(percent_squared.numerator) / Decimal(percent_squared.denominator)).sqrt()
    return canonical_decimal(quantize(percent, 6)), percent_squared > Fraction(Decimal(threshold)) ** 2


def movement(start: date, end: date, basis: str, points: list[tuple], *, volatility_threshold: str | None = None) -> dict:
    """Points are ordered (day, account-scope identity, observed total)."""
    available = [point for point in points if point[0] <= end]
    closing = available[-1] if available else None
    if basis == 'record':
        opening = available[-2] if len(available) > 1 else None
        selected = available[-3:]
        closing_in_range = closing is not None
    else:
        opening = next((point for point in reversed(available) if point[0] < start), None)
        selected = ([opening] if opening else []) + [point for point in available if point[0] >= start]
        closing_in_range = bool(closing and closing[0] >= start)

    comparable = []
    if closing_in_range and closing[2] is not None:
        for point in reversed(selected):
            if point[1] != closing[1] or point[2] is None:
                break
            comparable.append(point)
    changes = [decimal_sub(newer[2], older[2]) for newer, older in zip(comparable, comparable[1:])]
    delta = None
    coverage = 'missing'
    if opening and closing_in_range:
        if opening not in comparable:
            coverage = 'scope-changed' if any(point[1] != closing[1] for point in selected) else 'missing'
        else:
            delta = decimal_sub(closing[2], opening[2])
            exact = basis == 'record' or (closing[0] == end and (start - opening[0]) == timedelta(days=1))
            coverage = 'exact' if exact else 'estimated'

    def day(point):
        return point[0].isoformat() if point else None

    def amount(point):
        return canonical_decimal(point[2]) if point and point[2] is not None else None

    result = {'startDate': day(opening), 'endDate': day(closing), 'opening': amount(opening),
              'closing': amount(closing), 'delta': canonical_decimal(delta) if delta is not None else None,
              'statistics': sample_statistics(changes), 'coverage': coverage}
    if volatility_threshold is not None:
        percent, warning = relative_volatility(changes, opening[2], volatility_threshold) if delta is not None else (None, False)
        result.update(volatilityPercent=percent, volatilityWarning=warning)
    return result
