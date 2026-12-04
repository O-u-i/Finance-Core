"""Finance-only backup formats. The repository owns restore transactions and undo."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from finance_core import plan_history
from finance_core.personal_finance_snapshot import PersonalFinanceSnapshot
from finance_core.debt_repayments import TABLE, create_table, table_exists, validate_history
from finance_core.schema_migration import (
    FINANCE_TABLES, LEGACY_TABLES, V2_TABLES, V4_TABLES, archive_living, fingerprint, register_ledger_accounts, rows, schema_version,
)


# Each historical format keeps its own table set. A new ledger schema needs
# an explicit full-backup format before it can advertise backup or restore.
BACKUP_FORMATS = {
    2: (2, tuple(V2_TABLES)),
    3: (3, tuple(FINANCE_TABLES)),
    4: (3, (*FINANCE_TABLES, TABLE)),
    5: (4, (*FINANCE_TABLES, TABLE, *V4_TABLES)),
}
FULL_FORMAT_BY_SCHEMA = {3: 3, 4: 5}


def unwrap_backup(backup: dict) -> dict:
    """Accept a backup document or the exact JSON envelope returned on download."""
    if backup.keys() <= {'data', 'workspaceId'} and isinstance(backup.get('data'), dict):
        return backup['data']
    return backup


def create_backup(connection: sqlite3.Connection, *, format_version: int = 2) -> dict:
    schema = schema_version(connection)
    if schema != 2 and schema not in FULL_FORMAT_BY_SCHEMA:
        raise ValueError('This ledger schema has no supported backup format.')
    if format_version == 3:
        if schema < 3:
            raise ValueError('Full Vault backup requires schema 3.')
        format_version = FULL_FORMAT_BY_SCHEMA[schema]
        if schema == 3 and table_exists(connection):
            # Old readers must refuse rather than silently discard the extension.
            format_version = 4
    elif format_version == 2:
        if schema >= 4 and (len(plan_history.history(connection)) > 1 or any(
                connection.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone() for table in V4_TABLES[1:])):
            raise ValueError('Living histories and draft records require a full Vault backup (format 5).')
        if table_exists(connection) and connection.execute(f'SELECT 1 FROM {TABLE} LIMIT 1').fetchone():
            raise ValueError('Debt arrangements require a full Vault backup (format 4); legacy export would lose reviewed timing.')
        if connection.execute("SELECT 1 FROM app_metadata WHERE key LIKE 'plan-repeat-months:%' LIMIT 1").fetchone():
            raise ValueError('Periodic plans require a full Vault backup (format 3); legacy format 2 would lose their schedules.')
    else:
        raise ValueError('Unsupported backup format.')
    source_schema, tables = BACKUP_FORMATS[format_version]
    payload = {table: (
        plan_history.history(connection) if table == plan_history.TABLE else
        [] if table == TABLE and not table_exists(connection) else rows(connection, table)
    ) for table in tables}
    return {'formatVersion': format_version, 'schemaVersion': source_schema,
            'createdAt': datetime.now(timezone.utc).isoformat(), 'payload': payload,
            'sha256': fingerprint(payload)}


def restore_legacy_real_types(connection: sqlite3.Connection, payload: dict) -> dict:
    """Old browser downloads erased .0 from integral REAL values."""
    candidate = dict(payload)
    for table in LEGACY_TABLES:
        values = payload.get(table)
        if not isinstance(values, list) or not values:
            continue
        real_columns = {row[1] for row in connection.execute(f'PRAGMA table_info({table})') if row[2] == 'REAL'}
        if real_columns:
            candidate[table] = [
                {key: float(value) if key in real_columns and type(value) is int and abs(value) <= 2**53 else value
                 for key, value in row.items()} if isinstance(row, dict) else row
                for row in values
            ]
    return candidate


def restore_backup(connection: sqlite3.Connection, backup: dict) -> dict[str, int]:
    """Validate and insert within the caller's existing writer reservation."""
    if not connection.in_transaction:
        raise RuntimeError('Restore requires the repository writer transaction.')
    version = backup.get('formatVersion')
    spec = BACKUP_FORMATS.get(version) if type(version) is int else None
    if spec is None or type(backup.get('schemaVersion')) is not int or backup['schemaVersion'] != spec[0]:
        supported = ', '.join(f'{fmt}/{entry[0]}' for fmt, entry in BACKUP_FORMATS.items())
        raise ValueError(f'Unsupported backup format/schema pair. Supported pairs: {supported}.')
    required_schema, insert_order = spec
    payload = backup.get('payload')
    if not isinstance(payload, dict):
        raise ValueError('Backup payload is missing.')
    current_schema = schema_version(connection)
    if current_schema != 2 and current_schema not in FULL_FORMAT_BY_SCHEMA:
        raise ValueError('This ledger schema has no supported backup restore.')
    if current_schema < required_schema:
        raise ValueError('Restore into an empty Vault with a compatible ledger schema.')
    if set(payload) != set(insert_order):
        raise ValueError('Backup contains missing or unknown tables.')
    if fingerprint(payload) != backup.get('sha256'):
        # Recover only if the reconstructed payload matches the original digest.
        payload = restore_legacy_real_types(connection, payload)
        if fingerprint(payload) != backup.get('sha256'):
            raise ValueError('Backup SHA-256 does not match its canonical payload. Download a fresh backup from the source Vault.')
    target_format = FULL_FORMAT_BY_SCHEMA.get(current_schema, 2)
    empty_tables = BACKUP_FORMATS[target_format][1]
    if current_schema == 3 and table_exists(connection):
        empty_tables = BACKUP_FORMATS[4][1]
    if any(connection.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone()
           for table in empty_tables if table != 'finance_migration_receipts_v3' and (table != TABLE or table_exists(connection))):
        raise ValueError('Backup restore requires an empty financial Vault, including all segments.')
    if version >= 3:
        connection.execute('DELETE FROM finance_migration_receipts_v3')
    if version >= 4:
        create_table(connection)
    counts = {}
    for table in insert_order:
        columns = [row[1] for row in connection.execute(f'PRAGMA table_info({table})')]
        values = payload[table]
        if not isinstance(values, list):
            raise ValueError(f'Backup table {table} must be a row list.')
        for row in values:
            if not isinstance(row, dict) or set(row) != set(columns):
                raise ValueError(f'Backup row shape for {table} does not match its ledger schema.')
            placeholders = ','.join('?' for _ in columns)
            connection.execute(f"INSERT INTO {table}({','.join(columns)}) VALUES ({placeholders})",
                               tuple(row[column] for column in columns))
        counts[table] = len(values)
    if connection.execute('PRAGMA foreign_key_check').fetchall():
        raise ValueError('Restored backup failed foreign-key validation.')
    if version == 2 and current_schema >= 3:
        register_ledger_accounts(connection)
        archive_living(connection)
    elif version >= 3:
        PersonalFinanceSnapshot(connection).validate_restored_state()
        validate_history(connection)
    if current_schema >= 4 and version < 5:
        seed = plan_history.baseline(connection, stamp=datetime.now(timezone.utc).isoformat())
        if seed['plans_json'] != '[]':
            plan_history.insert(connection, seed)
    if version == 5:
        if not payload[plan_history.TABLE]:
            raise ValueError('Full Living backups must carry their cash-flow plan baseline.')
        from finance_core.living_repository import validate_restored_state
        validate_restored_state(PersonalFinanceSnapshot(connection))
    return counts
