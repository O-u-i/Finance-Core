"""Backups round-trip across Vaults without changing hashed or closed facts."""
import json
import sqlite3
from pathlib import Path

import pytest

from finance_core import personal_finance, personal_finance_snapshot, schema_migration
from finance_core.database import connect, transaction
from finance_core.debt_repayments import TABLE, create_table
from finance_core.ledger_backup import FULL_FORMAT_BY_SCHEMA
from finance_core.ledger_repository import LedgerRepository
from finance_core.registry import VaultManager
from test_debt_repayments import ARRANGEMENTS, confirm, debt_foundation, draft as debt_draft
from test_living_package import complete, configure, ok, plan, publish, save_balance
from test_personal_finance import MONTH, draft, observe, seed_personal, totals
from test_v2 import client, create_and_post


def provision_schema_three(manager, workspace_id, *, debt_extension=False):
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
            if debt_extension:
                create_table(connection)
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
        assert restored['schemaVersion'] == schema_migration.CURRENT_SCHEMA
        assert restored['formatVersion'] == FULL_FORMAT_BY_SCHEMA[schema_migration.CURRENT_SCHEMA]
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


@pytest.mark.parametrize('format_version', [3, 4])
def test_schema_three_living_history_is_readable_after_restore_to_current_schema(tmp_path, monkeypatch, format_version):
    def provision(manager, workspace_id):
        provision_schema_three(manager, workspace_id, debt_extension=format_version == 4)

    with client(tmp_path) as api:
        destination = api.prefix
        with monkeypatch.context() as scope:
            scope.setattr(VaultManager, 'provision', provision)
            source = ok(api.post('/api/v3/workspaces', json={'displayName': 'Earlier records', 'kind': 'sandbox'}), 201)
        api.prefix = '/api/v3/workspaces/' + source['id']
        configure(api)
        for identity, day, amount in [('initial', '2026-08-10', '12.25'), ('more-recent', '2026-08-31', '15.75')]:
            ok(api.post('/api/v2/balance-records', json={'id': identity, 'subjectId': 'wallet', 'observedDate': day,
               'currency': 'CNY', 'amount': amount, 'source': 'Synthetic dated statement', 'confirmed': True}), 201)
        observe(api, 'wallet', MONTH, 'balance', '14')
        observe(api, 'loan', '2026-07', 'balance', '11')
        observe(api, 'loan', MONTH, 'balance', '9')
        observe(api, 'loan', '2026-09', 'balance', '999', confirmed=False)
        observe(api, 'loan', '2026-10', 'balance', '2')
        ok(api.post('/api/v2/non-financial-assets', json={'id': 'fixture-asset', 'name': 'Fixture asset', 'assetType': 'vehicle',
              'currency': 'CNY', 'purchasedDate': '2026-07-01', 'purchaseCost': '100', 'ownerPartyId': 'owner'}), 201)
        observe(api, 'fixture-asset', MONTH, 'valuation', '50')
        create_and_post(api, {'id': 'funding', 'date': '2026-08-31', 'description': 'Fixture funding',
                              'balancingCommodityCode': 'CNY', 'postings': [
                                  {'id': 'funding-1', 'accountId': 'pool', 'side': 'debit', 'units': '100', 'commodityCode': 'CNY'},
                                  {'id': 'funding-2', 'accountId': 'capital', 'side': 'credit', 'units': '100', 'commodityCode': 'CNY'},
                              ]})
        window = 'from=2026-08-01&to=2026-08-31'
        prior_paths = ['/balance-records', '/monthly-observations', '/reports/overview?' + window,
                       '/reports/living-recorded-balances?month=2026-08']
        prior = {path: ok(api.get('/api/v2' + path)) for path in prior_paths}
        living = prior['/reports/overview?' + window]['currencies'][0]['living']
        assert living['balance']['knownSubtotal'] == '15.75'
        assert living['balance']['lastChange'] == '3.5'
        assert living['totalAssets']['knownSubtotal'] == '65.75'
        assert {item['amount'] for item in prior['/monthly-observations']} == {'14', '11', '9', '999', '2', '50'}
        backup = ok(api.get('/api/v2/vault-backup'))
        assert (backup['schemaVersion'], backup['formatVersion']) == (3, format_version)
        ok(api.post(destination + '/vault-backup/restore', json=backup), 201)
        assert {path: ok(api.get(destination + path)) for path in prior_paths} == prior
        assert ok(api.get(destination + '/living-records')) == []

        def report(name, basis, start, end):
            result = ok(api.get(f'{destination}/reports/{name}?from={start}&to={end}&basis={basis}'))
            return next(row for row in result['currencies'] if row['currency'] == 'CNY')

        for basis in ('period', 'record'):
            overview = report('overview-comparison', basis, '2026-08-11', '2026-08-31')
            review = report('living-review', basis, '2026-08-11', '2026-08-31')
            assert overview['earlierLiving'] == review['earlierLiving']
            assert overview.get('retainedLiving') is None
            earlier = review['earlierLiving']
            assert earlier['balance']['opening']['knownSubtotal'] == '12.25'
            assert earlier['balance']['closing']['knownSubtotal'] == living['balance']['knownSubtotal']
            assert earlier['balance']['closing']['lastDate'] == '2026-08-31'
            assert earlier['balance']['delta'] == living['balance']['lastChange']
            assert earlier['liabilities']['opening']['lastDate'] == '2026-07'
            assert earlier['liabilities']['closing']['lastDate'] == '2026-08'
            assert earlier['liabilities']['closing']['knownSubtotal'] == '9'
            assert earlier['liabilities']['delta'] == '-2'
            assert overview['earlierTotalAssets'] == living['totalAssets']
            assert review['balance']['closing'] is None and review['cash']['status'] == 'incomplete'
            assert review['cash']['actualInflow'] is None and review['cash']['actualOutflow'] is None
            assert review['wealthPlanGap'] is None
            chart = overview['chartHistory']
            assert chart['earlierCategories'] == ['living-balance', 'living-liability']
            plotted = {row['id']: row for row in chart['series']}
            if basis == 'record':
                assert chart['dates'] == ['2026-07-31', '2026-08-10', '2026-08-31', '2026-08-31']
                assert chart['recordLabels'][-2:] == ['Investment · Fixture funding', 'Day end']
                assert plotted['living-balance:total']['points'][-3:] == ['12.25', '12.25', '15.75']
                assert plotted['living-liability:total']['points'][-3:] == ['11', '11', '9']
                assert plotted['investment-cash:total']['points'][-2:] == ['100', '100']
            else:
                assert chart['dates'] == ['2026-07-31', '2026-08-10', '2026-08-31']
                assert plotted['living-balance:total']['points'] == [None, '12.25', '15.75']
                assert plotted['living-liability:total']['points'] == ['11', '11', '9']
            assert plotted['living:wallet']['sharePercent'] == '100'
            assert all(row['segment'] != 'living' for row in overview['history']['series'])
            assert overview['movement']['balance']['statistics']['count'] == 0

        too_early = report('living-review', 'period', '2026-07-01', '2026-07-30')
        assert too_early['earlierLiving'] is None
        pending = report('living-review', 'period', '2026-09-01', '2026-09-30')['earlierLiving']
        assert pending['liabilities']['opening']['knownSubtotal'] == '9'
        assert pending['liabilities']['closing']['knownSubtotal'] is None
        assert pending['liabilities']['delta'] is None and pending['balance']['delta'] is None
        gap = report('overview-comparison', 'period', '2026-09-01', '2026-09-30')['chartHistory']
        debt = next(row for row in gap['series'] if row['id'] == 'living-liability:total')
        assert debt['points'] == ['9', None]
        restored = ok(api.get(destination + '/vault-backup'))
        assert {table: restored['payload'][table] for table in backup['payload']} == backup['payload']
        assert ok(api.get('/api/v2/vault-backup'))['sha256'] == backup['sha256']

        api.prefix = destination
        complete(api, '2026-09-03', '70')
        after = report('overview-comparison', 'record', '2026-09-03', '2026-09-03')
        assert after['earlierLiving'] is None
        assert after['living']['balance']['knownSubtotal'] == '70'
        assert after['movement']['balance']['delta'] is None
        assert after['retainedLiving']['balance']['closing']['knownSubtotal'] == '15.75'
        assert after['retainedLiving']['balance']['closing']['lastDate'] == '2026-08-31'
        assert after['retainedLiving']['liabilities']['closing']['knownSubtotal'] == '9'
        assert after['retainedLiving']['liabilities']['closing']['lastDate'] == '2026-08'
        assert report('living-review', 'record', '2026-09-03', '2026-09-03')['earlierLiving'] is None
        for comparison in (
            after,
            report('overview-comparison', 'period', '2026-09-01', '2026-09-30'),
            report('overview-comparison', 'period', '2026-09-02', '2026-09-30'),
        ):
            assert comparison['retainedLiving']['balance']['closing']['knownSubtotal'] == '15.75'
            balance = comparison['earlierToPublished']['balance']
            assert balance['opening']['knownSubtotal'] == '15.75'
            assert balance['opening']['lastDate'] == '2026-08-31'
            assert balance['endDate'] == '2026-09-03'
            assert balance['closing'] == '70'
            assert balance['delta'] == '54.25'
            debt = comparison['earlierToPublished']['liabilities']
            assert debt['opening']['lastDate'] == '2026-08'
            assert debt['delta'] == '491'
            chart = comparison['chartHistory']
            index = max(i for i, day in enumerate(chart['dates']) if day == '2026-08-31')
            series = {row['id']: row for row in chart['series']}
            assert series['earlier:living-balance:total']['points'][index] == '15.75'
            assert series['living-balance:total']['points'][index] is None
            assert comparison['movement']['balance']['delta'] is None
        for comparison in (after, report('overview-comparison', 'period', '2026-08-01', '2026-09-03')):
            chart = comparison['chartHistory']
            series = {row['id']: row for row in chart['series']}
            for day, amount in [('2026-08-10', '12.25'), ('2026-08-31', '15.75')]:
                index = max(i for i, point_day in enumerate(chart['dates']) if point_day == day)
                assert series['earlier:living:wallet']['points'][index] == amount
                assert series['living:wallet']['points'][index] is None
            assert series['earlier:living:wallet']['points'][-1] is None
            assert series['living:wallet']['points'][-1] == '70'
            assert comparison['movement']['balance']['statistics']['count'] == 0
        no_opening = report('overview-comparison', 'period', '2026-08-01', '2026-09-03')
        assert 'balance' not in no_opening['earlierToPublished']
        assert no_opening['earlierToPublished']['liabilities']['delta'] == '489'
        assert no_opening['retainedLiving']['balance']['closing']['knownSubtotal'] == '15.75'
        assert ok(api.get(destination + '/balance-records')) == prior['/balance-records']
        earlier_period = report('overview-comparison', 'period', '2026-08-11', '2026-08-31')
        assert earlier_period['earlierLiving']['balance']['closing']['knownSubtotal'] == '15.75'
        assert earlier_period.get('retainedLiving') is None
        later_period = report('overview-comparison', 'period', '2026-10-01', '2026-10-31')
        assert later_period['earlierLiving']['balance'] is None
        assert later_period['earlierLiving']['liabilities']['closing']['knownSubtotal'] == '2'
        assert later_period['earlierToPublished'] is None
        chart = later_period['chartHistory']
        assert chart['earlierCategories'] == ['living-balance', 'living-liability']
        values = {row['id']: row['points'][-1] for row in chart['series']}
        assert values['living-balance:total'] == '70' and values['earlier:living-liability:total'] == '2'
        pending_record = report('overview-comparison', 'record', '2026-09-30', '2026-09-30')
        assert pending_record['retainedLiving']['liabilities'] is None
        assert pending_record['earlierToPublished']['liabilities']['delta'] == '491'
        complete(api, '2026-09-04', '70')
        after_two = report('overview-comparison', 'record', '2026-09-04', '2026-09-04')
        assert after_two['retainedLiving'] == after['retainedLiving']
        assert after_two['earlierToPublished'] is None
        assert after_two['movement']['balance']['delta'] == '0'
        assert after_two['movement']['balance']['statistics']['count'] == 1
        preferred = report('overview-comparison', 'period', '2026-09-04', '2026-09-04')
        assert preferred['earlierToPublished'] is None
        assert preferred['movement']['balance']['delta'] == '0'


def test_chart_keeps_every_observation_used_for_a_retained_opening(tmp_path, monkeypatch):
    with client(tmp_path) as api:
        destination = api.prefix
        with monkeypatch.context() as scope:
            scope.setattr(VaultManager, 'provision', provision_schema_three)
            source = ok(api.post('/api/v3/workspaces', json={'displayName': 'Synthetic history source', 'kind': 'sandbox'}), 201)
        api.prefix = '/api/v3/workspaces/' + source['id']
        configure(api)
        ok(api.post('/api/v2/commodities', json={'code': 'MYR', 'kind': 'currency', 'scale': 2,
                                                'name': 'Fixture MYR'}), 201)
        ok(api.post('/api/v2/financial-accounts', json={
            'id': 'second-loan', 'code': 'second-loan', 'name': 'Fixture installment',
            'type': 'liability', 'segment': 'living', 'balanceSource': 'monthly_snapshot',
            'allowedCommodityCodes': ['CNY'], 'ownerPartyId': 'owner',
        }), 201)
        ok(api.post('/api/v2/financial-accounts', json={
            'id': 'myr-wallet', 'code': 'myr-wallet', 'name': 'Fixture MYR wallet',
            'type': 'asset', 'segment': 'living', 'balanceSource': 'monthly_snapshot',
            'allowedCommodityCodes': ['MYR'], 'ownerPartyId': 'owner',
        }), 201)
        for account, day, currency, amount in [('loan', '2026-11-01', 'CNY', '24'),
                                              ('second-loan', '2026-11-18', 'CNY', '16'),
                                              ('wallet', '2026-11-18', 'CNY', '10'),
                                              ('myr-wallet', '2026-11-18', 'MYR', '7')]:
            ok(api.post('/api/v2/balance-records', json={'id': account + '-opening', 'subjectId': account,
               'observedDate': day, 'currency': currency, 'amount': amount, 'source': 'Fixture statement',
               'confirmed': True}), 201)
        backup = ok(api.get('/api/v2/vault-backup'))
        assert backup['schemaVersion'] == 3
        ok(api.post(destination + '/vault-backup/restore', json=backup), 201)
        retained = next(row for row in ok(api.get(destination + '/balance-records')) if row['id'] == 'loan-opening')
        assert (retained['observedDate'], retained['currency'], retained['amount'], retained['confirmed']) == (
            '2026-11-01', 'CNY', '24', True)
        api.prefix = destination
        for account, amount in [('wallet', '11'), ('loan', '21'), ('second-loan', '14'), ('myr-wallet', '9')]:
            draft = save_balance(api, '2026-12-05', account, amount)
        ok(publish(api, '2026-12-05', draft), 201)

        for basis, start, end in [
            ('period', '2026-12-01', '2026-12-31'),
            ('period', '2026-11-01', '2026-11-30'),
            ('period', '2026-10-31', '2026-12-08'),
            ('period', '2026-11-01', '2026-12-08'),
            ('period', '2026-11-01', '2026-11-01'),
            ('record', '2026-12-08', '2026-12-08'),
        ]:
            report = ok(api.get(f'/api/v2/reports/overview-comparison?from={start}&to={end}&basis={basis}'))
            item = next(row for row in report['currencies'] if row['currency'] == 'CNY')
            chart = item['chartHistory']
            index = chart['dates'].index('2026-11-01')
            series = {row['id']: row['points'] for row in chart['series']}
            prefix = 'earlier:' if 'earlier:living:loan' in series else ''
            assert series[prefix + 'living:loan'][index] == '24'
            assert series[prefix + 'living-liability:total'][index] is None
            assert all(len(points) == len(chart['dates']) for points in series.values())
            myr = next((row for row in report['currencies'] if row['currency'] == 'MYR'), None)
            if end >= '2026-11-18':
                assert myr is not None
            if myr is not None:
                myr_chart = myr['chartHistory'] or myr['history']
                assert all(not row['id'].endswith('living:loan') for row in myr_chart['series'])
            if start == '2026-12-01':
                assert item['earlierToPublished']['liabilities']['opening']['earliestDate'] == '2026-11-01'
                assert item['earlierToPublished']['liabilities']['delta'] == '-5'
                assert item['movement']['liabilities']['delta'] is None


def test_unmapped_future_ledger_schema_cannot_export_or_restore_an_old_format():
    connection = connect(':memory:')
    try:
        ledger = LedgerRepository(connection)
        archive = ledger.create_backup(format_version=3)
        future_schema = schema_migration.CURRENT_SCHEMA + 1
        connection.execute('INSERT INTO schema_migrations VALUES (?, ?, ?)',
                           (future_schema, 'synthetic future schema', '2026-08-31T00:00:00+00:00'))
        for export_format in (2, 3):
            with pytest.raises(ValueError, match='no supported backup format'):
                ledger.create_backup(format_version=export_format)
        with pytest.raises(ValueError, match='no supported backup restore'):
            ledger.restore_backup(archive)
    finally:
        connection.close()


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
