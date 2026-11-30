"""Bounded as-of evidence for a portfolio linked to explicit FC accounts."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from finance_core.ledger import decimal_add, decimal_sub, decimal_sum
from finance_core.ledger_reports import valued_holding
from finance_core.models_v2 import canonical_decimal
from finance_core.personal_finance import effective_date

SHANGHAI = timezone(timedelta(hours=8))


def validate_accounts(repo, holding_ids, realized_ids):
    for ids, types in ((holding_ids, {'asset'}), (realized_ids, {'income', 'expense'})):
        for account_id in ids:
            account = repo.get_account(account_id)
            if account is None or account.type not in types:
                raise ValueError('Select existing holding and realized P&L accounts of the appropriate types.')


def latest_quote(connection, lot, cutoff):
    latest = None
    for row in connection.execute(
        'SELECT id,price,as_of FROM price_quotes_v2 WHERE commodity_code=? AND quote_commodity_code=?',
        (lot['commodity_code'], lot['cost_commodity_code']),
    ):
        try:
            if len(row['as_of']) == 10:
                stamp = datetime.combine(date.fromisoformat(row['as_of']), datetime.min.time(), SHANGHAI)
            else:
                stamp = datetime.fromisoformat(row['as_of'])
                if stamp.utcoffset() is None:
                    continue
            if stamp.astimezone(SHANGHAI).date() > cutoff:
                continue
        except (ValueError, OverflowError):
            continue
        key = (stamp, row['id'])
        if latest is None or key > latest[0]:
            latest = key, row
    return latest[1] if latest else None


def lot_at(movements, acquired, cutoff):
    units = cost = Decimal(0)
    acquisitions = 0
    dated = [(effective_date(row['date']), row) for row in movements]
    for day, movement in sorted(dated, key=lambda pair: pair[0]):
        if day < acquired:
            raise ValueError('Lot movement precedes its acquisition.')
        if day > cutoff:
            break
        if movement['action'] in {'acquire', 'restore'}:
            units = decimal_add(units, Decimal(movement['units']))
            cost = decimal_add(cost, Decimal(movement['cost']))
            acquisitions += movement['action'] == 'acquire'
        else:
            units = decimal_sub(units, Decimal(movement['units']))
            cost = decimal_sub(cost, Decimal(movement['cost']))
        if units < 0 or cost < 0 or (units == 0 and cost != 0):
            raise ValueError('Selected lot history does not reconcile at the review date.')
    if acquisitions != int(acquired <= cutoff):
        raise ValueError('The selected lot lacks a matching acquisition.')
    return units, cost


def portfolio_outcome(repo, *, holding_ids, realized_ids, from_date, as_of):
    validate_accounts(repo, holding_ids, realized_ids)
    connection = repo.connection
    holding_slots = ','.join('?' for _ in holding_ids)
    first, cutoff = date.fromisoformat(from_date), date.fromisoformat(as_of)
    positions = []
    quotes = {}
    lot_units = defaultdict(Decimal)
    for lot in connection.execute(
        f'SELECT * FROM lots_v2 WHERE account_id IN ({holding_slots}) '
        'ORDER BY commodity_code,acquired_date,id', holding_ids,
    ):
        movements = connection.execute(
            'SELECT m.action,m.units,m.cost,e.date FROM lot_movements_v2 m '
            'JOIN journal_entries_v2 e ON e.id=m.entry_id WHERE m.lot_id=? ORDER BY e.posted_at,e.rowid,m.rowid',
            (lot['id'],),
        )
        units, cost = lot_at(movements, effective_date(lot['acquired_date']), cutoff)
        key = lot['account_id'], lot['commodity_code']
        lot_units[key] = decimal_add(lot_units[key], units)
        if not units:
            continue
        if len(positions) == 300:
            raise ValueError('The selected portfolio exceeds the whole-evidence holding limit.')
        quote_key = lot['commodity_code'], lot['cost_commodity_code']
        if quote_key not in quotes:
            quotes[quote_key] = latest_quote(connection, lot, cutoff)
        row = dict(lot, remaining_units=canonical_decimal(units), remaining_cost=canonical_decimal(cost))
        positions.append(valued_holding(repo, row, quotes[quote_key]))

    booked_units = defaultdict(Decimal)
    for row in connection.execute(
        'SELECT p.account_id,p.commodity_code,p.units,p.side,e.date,c.kind FROM postings_v2 p '
        'JOIN journal_entries_v2 e ON e.id=p.entry_id JOIN commodities_v2 c ON c.code=p.commodity_code '
        f'WHERE p.account_id IN ({holding_slots})', holding_ids,
    ):
        key = row['account_id'], row['commodity_code']
        if (row['kind'] == 'security' or key in lot_units) and effective_date(row['date']) <= cutoff:
            value = Decimal(row['units'])
            booked_units[key] = decimal_add(booked_units[key], value if row['side'] == 'debit' else value.copy_negate())
    if any(lot_units[key] != booked_units[key] for key in set(lot_units) | set(booked_units)):
        raise ValueError('The selected security postings do not reconcile to tracked lots.')

    realized = defaultdict(Decimal)
    gaps = defaultdict(int)
    nominated = set(realized_ids)
    exits = connection.execute(
        'SELECT DISTINCT e.id,e.date,e.balancing_commodity_code FROM journal_entries_v2 e '
        'JOIN lot_movements_v2 m ON m.entry_id=e.id JOIN lots_v2 l ON l.id=m.lot_id '
        f"WHERE l.account_id IN ({holding_slots}) AND m.action IN ('dispose','restore')", holding_ids,
    )
    for entry in exits:
        if not first <= effective_date(entry['date']) <= cutoff:
            continue
        currency = entry['balancing_commodity_code']
        mixed = connection.execute(
            'SELECT 1 FROM postings_v2 p JOIN commodities_v2 c ON c.code=p.commodity_code '
            'LEFT JOIN lot_movements_v2 m ON m.posting_id=p.id '
            f"WHERE p.entry_id=? AND p.account_id NOT IN ({holding_slots}) AND (c.kind='security' OR m.id IS NOT NULL) LIMIT 1",
            (entry['id'], *holding_ids),
        ).fetchone()
        postings = [
            row for row in connection.execute(
                'SELECT account_id,side,valuation_amount FROM postings_v2 WHERE entry_id=?', (entry['id'],),
            ) if row['account_id'] in nominated
        ]
        if mixed or not postings:
            gaps[currency] += 1
            continue
        realized[currency] = decimal_add(realized[currency], decimal_sum(
            Decimal(row['valuation_amount']) if row['side'] == 'credit' else Decimal(row['valuation_amount']).copy_negate()
            for row in postings
        ))

    by_currency = defaultdict(list)
    for position in positions:
        by_currency[position['costCommodityCode']].append(position['unrealizedPnL'])
    summaries = []
    for currency in sorted(set(by_currency) | set(realized) | set(gaps)):
        valuations = by_currency[currency]
        missing = valuations.count(None)
        summaries.append({
            'currency': currency,
            'missingPriceCount': missing,
            'unattributedDisposalCount': gaps[currency],
            'unrealizedPnL': None if missing else canonical_decimal(decimal_sum(Decimal(v) for v in valuations)),
            'realizedPnL': None if gaps[currency] or not realized_ids else canonical_decimal(realized[currency]),
        })
    return {
        'fromDate': from_date,
        'asOf': as_of,
        'holdingAccountIds': holding_ids,
        'realizedAccountIds': realized_ids,
        'valuationBasis': 'latest-recorded-same-currency-quote-through-as-of',
        'holdings': positions,
        'currencies': summaries,
        'externalCompleteness': 'unknown',
    }
