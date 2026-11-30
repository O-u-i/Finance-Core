"""FC registry persistence for approvals and non-accounting review receipts."""
from datetime import timedelta
import json
from secrets import token_hex

from finance_core.portfolio_review_contract import canonical
from finance_core.registry import REVIEW_SCOPE, REVIEW_TOKEN_PREFIX, now

ITEM_PREFIX = 'portfolio-review:'
APPROVAL_TABLE = 'portfolio_review_approvals'
RECEIPT_TABLE = 'portfolio_review_receipts'


def _installed(store, table):
    return store.connection.execute(
        'SELECT 1 FROM sqlite_master WHERE type=? AND name=?', ('table', table),
    ).fetchone() is not None


def approve(store, workspace_id, summary, checksum, scope):
    approved = now()
    expiry = (approved + timedelta(minutes=30)).isoformat()
    scope_json = canonical(scope).decode('utf-8')
    with store.transaction():
        store.connection.execute(f"""
            CREATE TABLE IF NOT EXISTS {APPROVAL_TABLE}(
                token_id TEXT PRIMARY KEY REFERENCES access_tokens(id) ON DELETE CASCADE,
                workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
                request_sha256 TEXT NOT NULL, plan_sha256 TEXT NOT NULL, scope_json TEXT NOT NULL,
                approved_at TEXT NOT NULL
            ) STRICT
        """)
        store.connection.execute(f"""
            CREATE TABLE IF NOT EXISTS {RECEIPT_TABLE}(
                id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
                request_sha256 TEXT NOT NULL, scope_json TEXT NOT NULL, summary_json TEXT NOT NULL,
                approved_at TEXT NOT NULL, received_at TEXT NOT NULL, UNIQUE(workspace_id,request_sha256)
            ) STRICT
        """)
        current = _by_checksum(store, workspace_id, checksum)
        if current is not None and current['scope_json'] != scope_json:
            raise ValueError('An existing receipt already binds this summary to a different portfolio scope.')
        token_id, secret = store.insert_access_token(
            'Portfolio review delivery', [workspace_id], [REVIEW_SCOPE], expiry, REVIEW_TOKEN_PREFIX,
        )
        store.connection.execute(
            f'INSERT INTO {APPROVAL_TABLE} VALUES(?,?,?,?,?,?)',
            (token_id, workspace_id, checksum, summary['plan_sha256'], scope_json, approved.isoformat()),
        )
    return {'tokenId': token_id, 'token': secret, 'expiresAt': expiry,
            'requestSha256': checksum, 'planSha256': summary['plan_sha256']}


def _approval(store, workspace_id, token_id, checksum, plan):
    row = store.connection.execute(
        f'SELECT * FROM {APPROVAL_TABLE} WHERE token_id=? AND workspace_id=? AND request_sha256=? AND plan_sha256=?',
        (token_id, workspace_id, checksum, plan),
    ).fetchone() if _installed(store, APPROVAL_TABLE) else None
    if row is None or not store.token_is_active(token_id):
        raise PermissionError('An active owner approval for these exact bytes and plan is required.')
    return row


def _by_checksum(store, workspace_id, checksum):
    return store.connection.execute(
        f'SELECT * FROM {RECEIPT_TABLE} WHERE workspace_id=? AND request_sha256=?', (workspace_id, checksum),
    ).fetchone()


def receipt(row, summary):
    return {
        'id': row['id'], 'contract': summary['contract'], 'requestSha256': row['request_sha256'],
        'planSha256': summary['plan_sha256'], 'protocolSha256': summary['protocol_sha256'],
        'reconciliationSha256': summary['reconciliation_sha256'], 'asOf': summary['as_of'],
        'approvedAt': row['approved_at'], 'receivedAt': row['received_at'],
    }


def accept(store, workspace_id, token_id, checksum, summary):
    with store.transaction():
        approval = _approval(store, workspace_id, token_id, checksum, summary['plan_sha256'])
        row = _by_checksum(store, workspace_id, checksum)
        if row is None:
            store.connection.execute(
                f'INSERT INTO {RECEIPT_TABLE} VALUES(?,?,?,?,?,?,?)',
                (token_hex(32), workspace_id, checksum, approval['scope_json'], canonical(summary).decode('utf-8'),
                 approval['approved_at'], now().isoformat()),
            )
            row = _by_checksum(store, workspace_id, checksum)
        if row['scope_json'] != approval['scope_json']:
            raise ValueError('This summary was received under a different portfolio scope.')
        return receipt(row, summary)


def read_receipt(store, workspace_id, receipt_id, *, delivery_token=None):
    with store.lock:
        row = store.connection.execute(
            f'SELECT * FROM {RECEIPT_TABLE} WHERE workspace_id=? AND id=?', (workspace_id, receipt_id),
        ).fetchone() if _installed(store, RECEIPT_TABLE) else None
        if row is None:
            raise LookupError('Portfolio review receipt was not found.')
        summary = json.loads(row['summary_json'])
        if delivery_token is not None:
            approval = _approval(store, workspace_id, delivery_token, row['request_sha256'], summary['plan_sha256'])
            if row['scope_json'] != approval['scope_json']:
                raise PermissionError('The approval does not cover this portfolio scope.')
        return receipt(row, summary), summary, json.loads(row['scope_json'])


def review_item(receipt_id, as_of):
    return {'id': ITEM_PREFIX + receipt_id, 'label': f'Portfolio review {as_of} ({receipt_id[:8]})',
            'kind': 'portfolio-review', 'segment': 'investment'}


def review_items(store, workspace_id, grant=None):
    """Only owners and explicit selected grants can discover review receipts."""
    with store.lock:
        if not _installed(store, RECEIPT_TABLE):
            return []
        if grant is None:
            rows = store.connection.execute(
                f'SELECT id,summary_json FROM {RECEIPT_TABLE} WHERE workspace_id=? LIMIT 501', (workspace_id,),
            )
        else:
            ids = [item[len(ITEM_PREFIX):] for item in grant['itemIds'] if item.startswith(ITEM_PREFIX)]
            if grant['mode'] != 'selected' or not ids:
                return []
            slots = ','.join('?' for _ in ids)
            rows = store.connection.execute(
                f'SELECT id,summary_json FROM {RECEIPT_TABLE} WHERE workspace_id=? AND id IN ({slots})',
                (workspace_id, *ids),
            )
        return [review_item(row['id'], json.loads(row['summary_json'])['as_of']) for row in rows]
