"""Append-only CF plan snapshots and their existing mutable editor projection."""
from datetime import date, datetime, timedelta, timezone
import json

from finance_core.models_v2 import MonthlyPlanV2
from finance_core.schema_migration import canonical, rows


TABLE = 'cf_plan_versions_v4'
REPEAT_PREFIX = 'plan-repeat-months:'
SHANGHAI = timezone(timedelta(hours=8))


def today() -> date:
    return datetime.now(SHANGHAI).date()


def stored_plans(connection) -> list[MonthlyPlanV2]:
    intervals = {key.removeprefix(REPEAT_PREFIX): json.loads(value) for key, value in
                 connection.execute("SELECT key,value FROM app_metadata WHERE key LIKE 'plan-repeat-months:%'")}
    return [MonthlyPlanV2.model_validate({
        'id': row['id'], 'kind': row['kind'], 'name': row['name'], 'amount': row['amount'],
        'commodityCode': row['commodity_code'], 'category': row['category'], 'note': row['note'],
        'recurringMonthly': bool(row['recurring_monthly']), 'dayOfMonth': row['day_of_month'],
        'startDate': row['start_date'], 'repeatEveryMonths': intervals.get(row['id'], 1),
    }) for row in connection.execute('SELECT * FROM monthly_plans_v2 ORDER BY kind,start_date,id')]


def plan_payload(plans) -> list[dict]:
    return [item.model_dump(by_alias=True) for item in sorted(plans, key=lambda plan: (plan.kind, plan.start_date, plan.id))]


def write_plan(connection, item: MonthlyPlanV2, *, create: bool) -> None:
    values = (item.kind, item.name, item.amount, item.commodity_code, item.category,
              int(item.recurring_monthly), item.day_of_month, item.start_date, item.note)
    if create:
        connection.execute(
            'INSERT INTO monthly_plans_v2(id,kind,name,amount,commodity_code,category,recurring_monthly,day_of_month,start_date,note) VALUES(?,?,?,?,?,?,?,?,?,?)',
            (item.id, *values),
        )
    else:
        result = connection.execute(
            'UPDATE monthly_plans_v2 SET kind=?,name=?,amount=?,commodity_code=?,category=?,recurring_monthly=?,day_of_month=?,start_date=?,note=? WHERE id=?',
            (*values, item.id),
        )
        if not result.rowcount:
            raise LookupError('Monthly plan was not found.')
    key = REPEAT_PREFIX + item.id
    if item.repeat_every_months == 1:
        connection.execute('DELETE FROM app_metadata WHERE key=?', (key,))
    else:
        connection.execute('INSERT INTO app_metadata VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                           (key, str(item.repeat_every_months)))


def remove_plan(connection, plan_id: str) -> None:
    if not connection.execute('DELETE FROM monthly_plans_v2 WHERE id=?', (plan_id,)).rowcount:
        raise LookupError('Monthly plan was not found.')
    connection.execute('DELETE FROM app_metadata WHERE key=?', (REPEAT_PREFIX + plan_id,))


def insert(connection, entry: dict) -> None:
    connection.execute(f'INSERT INTO {TABLE} VALUES(?,?,?,?,?,?)', (
        entry['version'], entry['effective_date'], entry['created_at'], entry['action'],
        entry['restored_from'], entry['plans_json'],
    ))


def baseline(connection, *, stamp: str | None = None) -> dict:
    # An untouched empty Vault has a virtual v1, so a full restore can insert the
    # source's v1 without replacing or deleting an immutable destination row.
    stamp = stamp or connection.execute('SELECT applied_at FROM schema_migrations WHERE version=4').fetchone()[0]
    return {'version': 1, 'effective_date': datetime.fromisoformat(stamp).astimezone(SHANGHAI).date().isoformat(),
            'created_at': stamp, 'action': 'baseline', 'restored_from': None,
            'plans_json': canonical(plan_payload(stored_plans(connection)))}


def history(connection) -> list[dict]:
    return rows(connection, TABLE) or [baseline(connection)]


def latest_saved_version(connection) -> dict | None:
    row = connection.execute(f'SELECT * FROM {TABLE} ORDER BY version DESC LIMIT 1').fetchone()
    return dict(row) if row is not None else None


def prepare(connection, expected: int | None) -> dict | None:
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE name=?", (TABLE,)).fetchone():
        return None
    last = latest_saved_version(connection)
    current = last if last is not None else baseline(connection)
    if expected is not None and current['version'] != expected:
        from finance_core.personal_finance_snapshot import RevisionConflict
        raise RevisionConflict('The cash-flow plan changed. Refresh and review its latest version.')
    if last is None:
        insert(connection, current)
    return current


def append(connection, previous: dict | None, action: str, restored_from: int | None = None) -> None:
    if previous is None:
        return
    stamp = datetime.now(timezone.utc)
    next_day = stamp.astimezone(SHANGHAI).date() + timedelta(days=1)
    insert(connection, {'version': previous['version'] + 1, 'action': action, 'created_at': stamp.isoformat(),
                        'effective_date': max(previous['effective_date'], next_day.isoformat()),
                        'restored_from': restored_from, 'plans_json': canonical(plan_payload(stored_plans(connection)))})


def validate_history(connection) -> None:
    versions = history(connection)
    effective = ''
    payloads = {}
    for version, entry in enumerate(versions, 1):
        plans = [MonthlyPlanV2.model_validate(plan) for plan in json.loads(entry['plans_json'])]
        day = entry['effective_date']
        stamp = datetime.fromisoformat(entry['created_at'])
        origin = entry['restored_from']
        if (version != entry['version'] or stamp.tzinfo is None or date.fromisoformat(day).isoformat() != day
                or day < effective or (entry['action'] == 'baseline') != (version == 1)
                or len({item.id for item in plans}) != len(plans)
                or (entry['action'] == 'restore' and (origin not in payloads or payloads[origin] != plan_payload(plans)))
                or (entry['action'] != 'restore' and origin is not None)):
            raise ValueError('Invalid cash-flow plan version history.')
        boundary = stamp.astimezone(SHANGHAI).date()
        if version > 1:
            boundary += timedelta(days=1)
        if day != max(effective, boundary.isoformat()):
            raise ValueError('Invalid cash-flow plan effective date.')
        effective = day
        payloads[version] = plan_payload(plans)
    if payloads[len(versions)] != plan_payload(stored_plans(connection)):
        raise ValueError('Cash-flow plan history does not match the current editor projection.')
