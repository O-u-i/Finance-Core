"""Backups round-trip across Vaults without changing hashed or closed facts."""
import json
import sqlite3
from pathlib import Path

import pytest

from finance_core import personal_finance, personal_finance_snapshot, schema_migration
from finance_core.database import transaction
from finance_core.debt_repayments import TABLE
from finance_core.registry import VaultManager
from test_debt_repayments import ARRANGEMENTS, confirm, debt_foundation, draft as debt_draft
from test_living_package import ok, plan
from test_personal_finance import MONTH, draft, seed_personal, totals
from test_v2 import client, create_and_post


def provision_schema_three(manager, workspace_id):
    path = manager.path_for(workspace_id)
    path.parent.mkdir(parents=True)
    connection = sqlite3.connect(path, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        schema = Path(schema_migration.__file__).with_name('schema.sql')
        connection.executescript(schema.read_text(encoding='utf-8'))
        connection.execute(
            "INSERT INTO living_accounts VALUES('old-wallet','Fixture wallet','CNY',4000.0,'','2026-08-01')")
        connection.execute("INSERT INTO account_options VALUES('Fixture precision',9007199254740993)")
        with transaction(connection):
            schema_migration.upgrade(connection)
    finally:
        connection.close()


@pytest.mark.parametrize('format_version', [3, 4])
def test_schema_three_backup_download_restores_without_js_numeric_round_trip(tmp_path, monkeypatch, format_version):
    with client(tmp_path) as api:
        target = api.prefix
        with monkeypatch.context() as scope:
            scope.setattr(VaultManager, 'provision', provision_schema_three)
            source = ok(api.post('/api/v3/workspaces', json={'displayName': 'Fixture schema 3', 'kind': 'sandbox'}), 201)
        api.prefix = '/api/v3/workspaces/' + source['id']
        if format_version == 4:
            debt_foundation(api)
            pending = ok(api.post(ARRANGEMENTS, json=debt_draft(api)), 201)
            ok(confirm(api, pending))
        else:
            ok(api.post('/api/v2/commodities', json={'code': 'CNY', 'name': 'Fixture CNY', 'kind': 'currency', 'scale': 2}), 201)
        ok(api.post('/api/v2/monthly-plans', json=plan()), 201)

        downloaded = api.get('/api/v2/vault-backup')
        original = ok(downloaded)
        assert original['schemaVersion'] == 3 and original['formatVersion'] == format_version
        assert b'"balance":4000.0' in downloaded.content and b'9007199254740993' in downloaded.content
        if format_version == 4:
            assert original['payload'][TABLE]
        browser_numbers = downloaded.content.replace(b'"balance":4000.0', b'"balance":4000', 1)
        destination = target + '/vault-backup'
        before = ok(api.get(destination))['sha256']
        for corrupt in (browser_numbers.replace(b'"balance":4000,', b'"balance":4001,', 1),
                        browser_numbers.replace(b'9007199254740993', b'9007199254740992', 1)):
            result = api.post(destination + '/restore', content=corrupt, headers={'Content-Type': 'application/json'})
            assert result.status_code == 422 and 'SHA-256' in result.json()['error']['message']
            assert ok(api.get(destination))['sha256'] == before

        raw = {'content': downloaded.content, 'headers': {'Content-Type': 'application/json'}}
        result = api.post(destination + '/restore', **raw)
        assert result.status_code == 201, result.text
        restored = ok(api.get(destination))
        assert restored['schemaVersion'] == 4 and restored['formatVersion'] == 5
        assert {table: restored['payload'][table] for table in original['payload']} == original['payload']
        initial_plan = ok(api.get(target + '/cf-plan-versions/1'))
        assert initial_plan['status'] == 'current' and initial_plan['plans'][0]['id'] == 'rent'
        blocked = api.post(destination + '/restore', **raw)
        assert blocked.status_code == 422 and 'empty financial Vault' in blocked.json()['error']['message']
        assert ok(api.get(destination))['sha256'] == restored['sha256']

        legacy_target = ok(api.post('/api/v3/workspaces', json={'displayName': 'Fixture old download restore', 'kind': 'sandbox'}), 201)
        legacy_destination = f"/api/v3/workspaces/{legacy_target['id']}/vault-backup"
        result = api.post(legacy_destination + '/restore', **{**raw, 'content': browser_numbers})
        assert result.status_code == 201, result.text
        recovered = ok(api.get(legacy_destination))['payload']
        assert schema_migration.fingerprint({table: recovered[table] for table in original['payload']}) == original['sha256']
        assert ok(api.get('/api/v2/vault-backup'))['sha256'] == original['sha256']


def test_restore_reproduces_legacy_month_close_without_accepting_a_changed_result(tmp_path, monkeypatch):
    with client(tmp_path) as api:
        seed_personal(api)
        ok(api.post('/api/v2/financial-accounts', json={
            'id': 'legacy-cash', 'code': 'CashCase', 'name': 'Fixture cash', 'type': 'asset', 'subtype': 'Cash',
            'allowedCommodityCodes': ['CNY'], 'segment': 'investment', 'balanceSource': 'ledger',
        }), 201)
        draft(api, 'accrue', 'interest', '5', interestAgreementId='fixed', specialPeriodConfirmed=True)
        create_and_post(api, {
            'id': 'tagged', 'date': '2026-08-25', 'description': 'Fixture tagged entry',
            'balancingCommodityCode': 'CNY', 'tags': ['personal-transfer:out:CNY'], 'postings': [
                {'id': 'tagged-1', 'accountId': 'legacy-cash', 'side': 'debit', 'units': '10', 'commodityCode': 'CNY'},
                {'id': 'tagged-2', 'accountId': 'capital', 'side': 'credit', 'units': '10', 'commodityCode': 'CNY'},
            ],
        })
        assert totals(api)[1]['ledgerTransferOutgoing'] == '10'

        def original_report(month, state, revision, **_):
            return personal_finance.calculate_report(month, state, revision, legacy_cash_roles=True)

        with monkeypatch.context() as scope:
            scope.setattr(personal_finance_snapshot, 'calculate_report', original_report)
            report, amounts = totals(api)
            assert report['coverage']['complete'] and amounts['ledgerTransferOutgoing'] == '0'
            ok(api.post('/api/v2/monthly-closes', json={'month': MONTH, 'expectedRevision': report['revision'],
                   'reason': 'Fixture legacy close', 'confirmed': True}), 201)
        backup = ok(api.get('/api/v2/vault-backup'))
        target = ok(api.post('/api/v3/workspaces', json={'displayName': 'Fixture close restore', 'kind': 'sandbox'}), 201)
        path = f"/api/v3/workspaces/{target['id']}/vault-backup"

        rows = backup['payload']['monthly_closes_v3']
        original_result, original_hash = rows[0]['result_json'], backup['sha256']
        modified = json.loads(original_result)
        modified['currencies'][0]['totals']['ledgerTransferOutgoing'] = '42'
        rows[0]['result_json'] = schema_migration.canonical(modified)
        backup['sha256'] = schema_migration.fingerprint(backup['payload'])
        before = ok(api.get(path))['sha256']
        assert api.post(path + '/restore', json=backup).status_code == 422
        assert ok(api.get(path))['sha256'] == before

        rows[0]['result_json'], backup['sha256'] = original_result, original_hash
        assert api.post(path + '/restore', json=backup).status_code == 201
        assert ok(api.get(path))['sha256'] == original_hash
