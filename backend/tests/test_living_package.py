from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path
import sqlite3

import pytest

from finance_core import ledger_repository, plan_history, schema_migration
from finance_core.database import connect, transaction
from finance_core.ledger_repository import LedgerRepository
from finance_core.models_v2 import MonthlyPlanV2
from finance_core.registry import VaultManager
from test_v2 import client, create_and_post


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()['data']


@pytest.fixture
def clock(monkeypatch):
    class Clock(datetime):
        instant = datetime(2026, 8, 28, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz) if tz is not None else cls.instant.replace(tzinfo=None)

    monkeypatch.setattr(plan_history, 'datetime', Clock)
    monkeypatch.setattr(schema_migration, 'datetime', Clock)
    return Clock


def configure(api):
    ok(api.post('/api/v2/commodities', json={'code': 'CNY', 'kind': 'currency', 'scale': 2, 'name': 'Fixture CNY'}), 201)
    ok(api.put('/api/v2/finance-parties/owner', json={'id': 'owner', 'name': 'Fixture owner'}))
    ok(api.put('/api/v2/personal-finance-settings', json={'reportingPartyId': 'owner', 'cutoverMonth': '2026-08',
                                                        'baselineConfirmed': False, 'baselineEvidence': 'Fixture baseline pending'}))
    for account, kind, segment, subtype in [('wallet', 'asset', 'living', 'cash'), ('loan', 'liability', 'living', ''),
                                            ('pool', 'asset', 'investment', 'cash'), ('capital', 'equity', 'investment', '')]:
        own = {'ownerPartyId': 'owner'} if segment == 'living' else {}
        ok(api.post('/api/v2/financial-accounts', json={
            'id': account, 'code': account, 'name': account, 'type': kind, 'subtype': subtype, 'segment': segment,
            'balanceSource': 'ledger' if segment == 'investment' else 'monthly_snapshot',
            'allowedCommodityCodes': ['CNY'], **own,
        }), 201)


def plan(amount='1000'):
    return {'id': 'rent', 'kind': 'expense', 'name': 'Rent', 'amount': amount, 'commodityCode': 'CNY',
            'category': 'Home', 'recurringMonthly': True, 'dayOfMonth': 20, 'startDate': '2026-08-20'}


def save_balance(api, day, account, amount, **values):
    path = f'/api/v2/living-record-drafts/{day}'
    draft = ok(api.get(path))
    return ok(api.put(path, json={'expectedRevision': draft['draftRevision'], 'expectedScope': draft['scopeRevision'],
                                 'balance': {'accountId': account, 'amount': amount, 'source': 'Fixture statement'}, **values}))


def publish(api, day, draft, reason=None):
    return api.post(f'/api/v2/living-record-drafts/{day}/publish', json={
        'expectedRevision': draft['draftRevision'], 'expectedScope': draft['scopeRevision'], 'confirmed': True, 'reason': reason})


def complete(api, day, amount, **values):
    save_balance(api, day, 'wallet', amount, **values)
    draft = save_balance(api, day, 'loan', '500')
    return ok(publish(api, day, draft), 201)


def get_review(api, basis, start, end, name='living-review'):
    report = ok(api.get(f'/api/v2/reports/{name}?from={start}&to={end}&basis={basis}'))
    return next(row for row in report['currencies'] if row['currency'] == 'CNY')


def movement(day, reference, amount, *, unplanned=False, **changes):
    return {'accountId': 'wallet', 'date': day, 'currency': 'CNY', 'direction': 'out', 'kind': 'expense',
            'amount': amount, 'purpose': 'Fixture expense', 'reference': reference, 'unplanned': unplanned, **changes}


def submit_cash(api, window, transactions, *, reason=None):
    return api.put(f"/api/v2/living-cash-windows/{window['closing']['observedDate']}", json={
        'openingRecordId': window['opening']['id'], 'expectedRecordId': window['closing']['id'],
        'expectedRevision': window['revision'], 'transactions': transactions, 'source': 'Fixture statement',
        'confirmed': True, 'reason': reason,
    })


def test_validate_and_publish_one_balance_batch_after_cash_review(tmp_path, clock):
    day = '2026-10-31'
    path = '/api/v2/living-record-drafts/' + day
    with client(tmp_path) as api:
        configure(api)
        ok(api.post('/api/v2/cf-plans?expectedVersion=1', json=plan()), 201)
        clock.instant = clock.instant.replace(month=11, day=1)
        complete(api, '2026-08-31', '3200')
        opening = complete(api, '2026-09-30', '3000')
        draft = ok(api.get(path))
        wallet = {'accountId': 'wallet', 'amount': '1750', 'source': 'Fixture wallet statement'}
        loan = {'accountId': 'loan', 'amount': '500', 'source': 'Fixture loan statement'}
        body = {'expectedScope': draft['scopeRevision'], 'expectedRevision': draft['draftRevision'],
                'balances': [wallet, loan]}
        assert api.post(path + '/validate', json={**body, 'balances': [wallet]}).status_code == 422
        assert api.post(path + '/validate', json={**body, 'balances': [wallet, {**loan, 'source': ' '}]}).status_code == 422
        assert api.post(path + '/validate', json={**body, 'balances': [wallet, loan, wallet]}).status_code == 422
        assert api.post(path + '/publish-validated', json={**body, 'confirmed': True}).status_code == 422

        def check(transactions, expected, allowed):
            candidate = {**body, 'transactions': transactions}
            result = ok(api.post(path + '/validate', json=candidate))
            review = result['report']['currencies'][0]
            assert review['wealth']['delta'] == '-1250'
            assert review['wealth']['statistics']['sampleVariance'] == '551250'
            assert review['balanceCashCheck']['errorPercent'] == expected
            assert review['balanceCashCheck']['warning'] is not allowed
            assert result['canPublish'] is allowed
            assert len(ok(api.get('/api/v2/living-records'))) == 2
            assert ok(api.get(path))['draftRevision'] is None
            return {**candidate, 'validationRevision': result['validationRevision'], 'confirmed': True}

        check([], '25', False)
        transactions = [movement(day, 'fixture-extra', '100', unplanned=True)]
        blocked = check(transactions, '15', False)
        assert api.post(path + '/publish-validated', json=blocked).status_code == 422
        transactions.append(movement(day, 'fixture-extra-2', '50', unplanned=True))
        ready = check(transactions, '10', True)
        assert api.post(path + '/publish-validated', json={**ready, 'balances': [{**wallet, 'source': 'Edited'}, loan]}).status_code == 409
        ok(api.put('/api/v2/living-review-thresholds', json={'expectedVersion': 0, 'volatilityPercent': '10', 'cashErrorPercent': '9'}))
        assert api.post(path + '/publish-validated', json=ready).status_code == 409
        ok(api.put('/api/v2/living-review-thresholds', json={'expectedVersion': 1, 'volatilityPercent': '10', 'cashErrorPercent': '10'}))
        ready = check(transactions, '10', True)
        record = ok(api.post(path + '/publish-validated', json=ready), 201)
        assert record['balanceExplanations']['openingRecordId'] == opening['id']
        assert len(record['balances']) == 2 and len(record['exceptions']) == 2
        assert api.post(path + '/publish-validated', json=ready).status_code == 409
        review = get_review(api, 'record', day, day)
        assert review['balanceCashCheck']['errorPercent'] == '10'
        assert review['cash']['status'] == 'incomplete'
        estimated = get_review(api, 'period', '2026-09-01', '2026-11-01')
        assert estimated['wealth']['coverage'] == 'estimated' and estimated['wealthWarning']
        assert estimated['balanceCashCheck'] is None
        window = ok(api.get('/api/v2/living-cash-windows/' + day))
        ok(submit_cash(api, window, [*transactions, movement(day, 'fixture-regular', '1100')]))
        assert get_review(api, 'record', day, day)['cash']['errorPercent'] == '10'


def test_investment_summary_ignores_unused_currency_but_requires_ownership_for_open_exposure(tmp_path, clock):
    with client(tmp_path) as api:
        configure(api)
        ok(api.post('/api/v2/commodities', json={'code': 'MYR', 'kind': 'currency', 'scale': 2, 'name': 'Fixture MYR'}), 201)
        for account, kind in [('myr-pool', 'asset'), ('myr-capital', 'equity')]:
            ok(api.post('/api/v2/financial-accounts', json={
                'id': account, 'code': account, 'name': account, 'type': kind, 'segment': 'investment', 'balanceSource': 'ledger',
                'allowedCommodityCodes': ['MYR'],
            }), 201)
        path = '/api/v2/reports/investment-monthly-summary?month=2026-10'
        empty = ok(api.get(path))
        assert empty['coverage']['complete'] and not empty['issues'] and not empty['currencies']
        create_and_post(api, {'id': 'myr-opening', 'date': '2026-09-01', 'description': 'Fixture MYR exposure',
                              'balancingCommodityCode': 'MYR', 'postings': [
                                  {'id': 'myr-open-1', 'accountId': 'myr-pool', 'side': 'debit', 'units': '100', 'commodityCode': 'MYR'},
                                  {'id': 'myr-open-2', 'accountId': 'myr-capital', 'side': 'credit', 'units': '100', 'commodityCode': 'MYR'},
                              ]})
        active = ok(api.get(path))
        assert not active['coverage']['complete']
        assert {(item['code'], item['subjectId']) for item in active['issues']} == {('OWNERSHIP_UNCLASSIFIED', 'MYR')}
        assert [(item['currency'], item['totals']['ownerInvestmentValue']) for item in active['currencies']] == [('MYR', None)]


def test_versions_restore_as_next_number_without_replacing_history(tmp_path, clock):
    with client(tmp_path) as api:
        configure(api)
        history = '/api/v2/cf-plan-versions'
        assert ok(api.get(history))['currentVersion'] == 1
        ok(api.post('/api/v2/cf-plans?expectedVersion=1', json=plan()), 201)
        ok(api.put('/api/v2/cf-plans/rent?expectedVersion=2', json=plan('1250')))
        forecast = ok(api.get('/api/v2/reports/cf-plans?month=2026-09'))
        assert forecast['versions'] == [3]
        assert forecast['currencies'][0]['outflow'] == '1250'
        clock.instant = clock.instant.replace(month=9, day=21)
        ok(api.delete('/api/v2/cf-plans/rent?expectedVersion=3'))
        assert api.delete('/api/v2/cf-plans/rent?expectedVersion=3').status_code == 409
        assert api.post(history + '/2/restore', json={'expectedVersion': 3}).status_code == 409
        restored = ok(api.post(history + '/2/restore', json={'expectedVersion': 4}), 201)
        assert restored['currentVersion'] == 5
        assert [row['status'] for row in restored['versions']] == ['current', *['archived'] * 4]
        assert restored['versions'][0]['restoredFrom'] == 2
        assert ok(api.get(history + '/3'))['plans'][0]['amount'] == '1250'
        assert ok(api.get(history + '/4'))['plans'] == []
        assert ok(api.get(history + '/5'))['plans'] == ok(api.get(history + '/2'))['plans']
        assert ok(api.get('/api/v2/reports/cf-plans?month=2026-09'))['currencies'][0]['outflow'] == '1250'
        assert ok(api.get('/api/v2/reports/cf-plans?month=2026-10'))['currencies'][0]['outflow'] == '1000'
        ok(api.put('/api/v2/cf-plans/rent?expectedVersion=5', json=plan('1300')))
        token = ok(api.get('/api/v2/undo/latest'))['undoToken']
        assert api.post('/api/v2/undo', json={'undoToken': token}).status_code == 200
        assert ok(api.get(history))['currentVersion'] == 7
        assert ok(api.get(history + '/7'))['plans'][0]['amount'] == '1000'
        assert ok(api.get(history + '/6'))['plans'][0]['amount'] == '1300'


def test_latest_plan_preview_reads_saved_version_independently_of_effective_history(tmp_path, clock):
    with client(tmp_path) as api:
        configure(api)
        ok(api.post('/api/v2/commodities', json={'code': 'MYR', 'kind': 'currency', 'scale': 2,
                                                'name': 'Fixture MYR'}), 201)
        ok(api.post('/api/v2/cf-plans?expectedVersion=1', json=plan()), 201)
        ok(api.put('/api/v2/cf-plans/rent?expectedVersion=2', json=plan('1250')))
        clock.instant = clock.instant.replace(month=12, day=7)
        item = {**plan('40'), 'id': 'supplies', 'name': 'Synthetic supplies', 'category': 'Essentials',
                'startDate': '2026-12-01', 'dayOfMonth': 4}
        ok(api.post('/api/v2/cf-plans?expectedVersion=3', json=item), 201)
        single = {**item, 'id': 'one-time', 'commodityCode': 'MYR', 'startDate': '2026-12-03',
                  'recurringMonthly': False, 'amount': '6'}
        delayed = {**item, 'id': 'next-month', 'commodityCode': 'MYR', 'startDate': '2026-12-07',
                   'dayOfMonth': 1, 'kind': 'income', 'amount': '8'}
        ok(api.post('/api/v2/cf-plans/confirm', json={'expectedVersion': 4,
            'add': [single, delayed],
            'edit': [{**item, 'kind': 'income'}], 'remove': []}))
        before = ok(api.get('/api/v2/vault-backup'))
        effective = ok(api.get('/api/v2/reports/cf-plans?month=2026-12'))
        assert [row['planId'] for row in effective['occurrences']] == ['rent']
        latest = ok(api.get('/api/v2/reports/cf-plan-preview?from=2026-12-01&to=2026-12-31'))
        assert latest['version'] == 5 and latest['effectiveDate'] == '2026-12-08'
        assert latest['currencies'] == [
            {'currency': 'CNY', 'inflow': '40', 'outflow': '1250', 'net': '-1210', 'count': 2},
            {'currency': 'MYR', 'inflow': '0', 'outflow': '6', 'net': '-6', 'count': 1},
        ]
        assert latest['categories'][0] == {'category': 'Essentials', 'currency': 'CNY',
                                           'inflow': '40', 'outflow': '0', 'net': '40', 'count': 1}
        assert [(row['planId'], row['dueDate'], row['kind']) for row in latest['occurrences']] == [
            ('one-time', '2026-12-03', 'expense'), ('supplies', '2026-12-04', 'income'), ('rent', '2026-12-20', 'expense')]
        assert latest['nextDueDates']['next-month'] == '2027-01-01'
        assert latest['plans'] == ok(api.get('/api/v2/cf-plan-versions/5'))['plans']
        assert api.get('/api/v2/reports/cf-plan-preview?from=2026-12-08&to=2026-12-01').status_code == 422
        assert ok(api.get('/api/v2/vault-backup'))['sha256'] == before['sha256']
        january = '/api/v2/reports/cf-plan-preview?from=2027-01-01&to=2027-01-31'
        assert ok(api.get(january))['currencies'][-1] == {
            'currency': 'MYR', 'inflow': '8', 'outflow': '0', 'net': '8', 'count': 1}
        ok(api.put('/api/v2/cf-plans/next-month?expectedVersion=5', json={**delayed, 'kind': 'expense'}))
        corrected = ok(api.get(january))
        assert corrected['version'] == 6
        assert corrected['currencies'][-1] == {
            'currency': 'MYR', 'inflow': '0', 'outflow': '8', 'net': '-8', 'count': 1}
        assert ok(api.get('/api/v2/cf-plan-versions/5'))['plans'] == latest['plans']


def test_confirm_cash_flow_plan_changes_appends_one_version_and_one_undo(tmp_path, clock):
    with client(tmp_path) as api:
        configure(api)
        history = '/api/v2/cf-plan-versions'
        ok(api.post('/api/v2/cf-plans?expectedVersion=1', json=plan()), 201)
        ok(api.post('/api/v2/cf-plans?expectedVersion=2', json={
            **plan('100'), 'id': 'old-service', 'name': 'Fixture old service', 'repeatEveryMonths': 6,
        }), 201)
        original = ok(api.get(history + '/3'))['plans']
        changed = {**plan('1250.25'), 'repeatEveryMonths': 3}
        added = {**plan('80'), 'id': 'new-service', 'name': 'Fixture new service'}
        update = {'expectedVersion': 3, 'add': [added], 'edit': [changed], 'remove': ['old-service']}

        assert ok(api.post('/api/v2/cf-plans/confirm', json=update)) is True
        assert [row['version'] for row in ok(api.get(history))['versions']] == [4, 3, 2, 1]
        assert ok(api.get(history + '/3'))['plans'] == original
        current = ok(api.get(history + '/4'))
        assert current['effectiveDate'] == '2026-08-29'
        assert [(item['id'], item['amount'], item['repeatEveryMonths']) for item in current['plans']] == [
            ('new-service', '80', 1), ('rent', '1250.25', 3),
        ]
        assert ok(api.get('/api/v2/monthly-plans')) == current['plans']
        assert ok(api.get('/api/v2/reports/cf-plans?month=2026-09'))['currencies'][0]['outflow'] == '80'
        assert api.post('/api/v2/cf-plans/confirm', json=update).status_code == 409

        token = ok(api.get('/api/v2/undo/latest'))['undoToken']
        assert api.post('/api/v2/undo', json={'undoToken': token}).status_code == 200
        assert ok(api.get(history))['currentVersion'] == 5
        assert ok(api.get(history + '/5'))['plans'] == original


def test_invalid_or_unchanged_cash_flow_plan_update_leaves_saved_state_intact(tmp_path, clock):
    with client(tmp_path) as api:
        configure(api)
        history = '/api/v2/cf-plan-versions'
        ok(api.post('/api/v2/cf-plans?expectedVersion=1', json=plan()), 201)
        original = ok(api.get(history + '/2'))['plans']
        previous_undo = ok(api.get('/api/v2/undo/latest'))
        endpoint = '/api/v2/cf-plans/confirm'
        update = {'expectedVersion': 2, 'add': [], 'edit': [], 'remove': []}
        assert api.post(endpoint, json=update).status_code == 422
        assert api.post(endpoint, json={**update, 'edit': [plan('1000.00')]}).status_code == 204
        assert api.post(endpoint, json={**update, 'edit': [plan('1200')], 'remove': ['rent']}).status_code == 422
        assert api.post(endpoint, json={**update, 'expectedVersion': None, 'edit': [plan('1200')]}).status_code == 409
        assert api.post(endpoint, json={**update, 'edit': [plan('1200')], 'remove': ['missing']}).status_code == 404
        assert api.post(endpoint, json={
            **update, 'add': [{**plan(), 'id': 'another-service'}], 'edit': [plan('1200.001')],
        }).status_code == 422
        assert ok(api.get(history))['currentVersion'] == 2
        assert ok(api.get('/api/v2/monthly-plans')) == original
        assert ok(api.get('/api/v2/undo/latest')) == previous_undo


@pytest.mark.parametrize('schema_version', [2, 3])
def test_confirm_legacy_cash_flow_plans_preserves_ledger_schema(tmp_path, monkeypatch, schema_version):
    def provision(manager, workspace_id):
        path = manager.path_for(workspace_id)
        path.parent.mkdir(parents=True)
        connection = sqlite3.connect(path, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.executescript(Path(schema_migration.__file__).with_name('schema.sql').read_text(encoding='utf-8'))
            if schema_version == 3:
                with transaction(connection):
                    schema_migration.upgrade(connection)
        finally:
            connection.close()

    monkeypatch.setattr(VaultManager, 'provision', provision)
    with client(tmp_path) as api:
        ok(api.post('/api/v2/commodities', json={'code': 'CNY', 'kind': 'currency', 'scale': 2, 'name': 'Fixture CNY'}), 201)
        ok(api.post('/api/v2/monthly-plans', json=plan()), 201)
        assert ok(api.post('/api/v2/cf-plans/confirm', json={
            'expectedVersion': None, 'add': [], 'edit': [plan('1250')], 'remove': [],
        })) is True
        assert ok(api.get('/api/v2/monthly-plans'))[0]['amount'] == '1250'
        assert api.get('/api/v2/health').json()['ledgerSchemaVersion'] == schema_version
        assert api.get('/api/v2/cf-plan-versions').status_code == 409


def provision_schema_four(manager, workspace_id):
    """Build the historical source independently of the default destination schema."""
    path = manager.path_for(workspace_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute('PRAGMA foreign_keys=ON')
        schema = Path(schema_migration.__file__).with_name('schema.sql')
        connection.executescript(schema.read_text(encoding='utf-8'))
        with transaction(connection):
            schema_migration.upgrade(connection)
            schema_migration.apply_schema(connection, schema.with_name('schema_v4.sql'))
            connection.execute('INSERT INTO schema_migrations VALUES (4, ?, ?)', (
                'living-records-and-cf-plan-history', schema_migration.datetime.now(timezone.utc).isoformat()))
    finally:
        connection.close()


def test_complete_records_period_cash_validation_threshold_and_restore(tmp_path, clock, monkeypatch):
    september, last = '2026-09-30', '2026-10-31'
    with client(tmp_path) as api:
        destination = api.prefix
        with monkeypatch.context() as scope:
            scope.setattr(VaultManager, 'provision', provision_schema_four)
            source = ok(api.post('/api/v3/workspaces', json={'displayName': 'Fixture schema 4', 'kind': 'sandbox'}), 201)
        api.prefix = '/api/v3/workspaces/' + source['id']
        configure(api)
        ok(api.post('/api/v2/cf-plans?expectedVersion=1', json=plan()), 201)
        clock.instant = clock.instant.replace(month=11, day=1)
        first = save_balance(api, '2026-08-31', 'wallet', '3000')
        assert publish(api, '2026-08-31', first).status_code == 422
        assert ok(api.get('/api/v2/living-records')) == []
        save_balance(api, '2026-09-01', 'loan', '450')
        assert publish(api, '2026-08-31', first).status_code == 422
        first_final = save_balance(api, '2026-08-31', 'loan', '500')
        assert publish(api, '2026-08-31', first).status_code == 409
        ok(publish(api, '2026-08-31', first_final), 201)
        complete(api, '2026-09-10', '2920')
        complete(api, september, '2800')
        period = get_review(api, 'period', '2026-09-01', september)
        assert (period['wealth']['delta'], period['wealth']['statistics']['sampleVariance']) == ('-200', '800')
        record = get_review(api, 'record', september, september)
        assert (record['wealth']['delta'], record['wealth']['statistics']['sampleVariance']) == ('-120', '800')
        comparison = get_review(api, 'period', '2026-09-01', september, 'overview-comparison')
        assert comparison['movement']['wealth'] == period['wealth']
        initial = movement(last, 'extra-1', '100', unplanned=True)
        original = complete(api, last, '1550', exceptions=[initial])
        cash_endpoint = '/api/v2/living-cash-windows/' + last
        window = ok(api.get(cash_endpoint))
        assert window['closing']['exceptions'][0]['reference'] == 'extra-1'
        assert submit_cash(api, window, [initial]).status_code == 422
        assert submit_cash(api, window, [initial, movement(last, 'EXTRA-1', '1150')]).status_code == 422
        ok(submit_cash(api, window, [initial, movement(last, 'base', '1150')]))
        warning = get_review(api, 'record', last, last)
        assert warning['wealthPlanGap'] == '-250'
        assert warning['wealthPercent'] == '-54.347826'
        assert warning['cash']['otherWealthMovement'] == '0'
        assert warning['wealthWarning'] and warning['cash']['warning']
        assert warning['cash']['errorPercent'] == '15'
        window = ok(api.get(cash_endpoint))
        assert submit_cash(api, window, [], reason='Fixture correction').status_code == 422
        assert get_review(api, 'record', last, last)['cash']['warning']
        final = [initial, movement(last, 'extra-2', '50', unplanned=True), movement(last, 'base', '1100')]
        ok(submit_cash(api, window, final, reason='Fixture correction'))
        exact = get_review(api, 'period', '2026-10-01', last)
        assert (exact['cash']['adjustedNetError'], exact['cash']['errorPercent'], exact['cash']['warning']) == ('-100', '10', False)
        estimated = get_review(api, 'period', '2026-10-01', '2026-11-01')
        assert estimated['wealth']['coverage'] == 'estimated' and estimated['cash']['status'] == 'incomplete'
        ok(api.put('/api/v2/living-review-thresholds', json={'expectedVersion': 0, 'volatilityPercent': '100', 'cashErrorPercent': '9'}))
        adjusted = get_review(api, 'record', last, last)
        assert not adjusted['wealthWarning'] and adjusted['cash']['warning']
        draft = save_balance(api, last, 'wallet', '1540')
        assert publish(api, last, draft).status_code == 422
        replacement = ok(publish(api, last, draft, reason='Correct fixture statement balance'), 201)
        assert replacement['supersedes'] == original['id']
        assert ok(api.get(f"/api/v2/living-records/{original['id']}"))['balances'][0]['amount'] == '1550'
        assert ok(api.get(cash_endpoint))['stale']['revision'] == 2
        assert get_review(api, 'record', last, last)['cash']['status'] == 'incomplete'
        save_balance(api, '2026-11-01', 'wallet', '1540')
        backup = ok(api.get('/api/v2/vault-backup'))
        # Retain schema 4 format 5 coverage when the default Vault schema advances.
        assert (backup['schemaVersion'], backup['formatVersion']) == (4, 5)
        prior = {path: ok(api.get(path)) for path in (
            '/api/v2/living-records', '/api/v2/cf-plan-versions', '/api/v2/living-record-drafts/2026-11-01',
            f'/api/v2/reports/living-review?from={last}&to={last}&basis=record',
            f'/api/v2/reports/overview-comparison?from={last}&to={last}&basis=record',
            f'/api/v2/reports/overview-comparison?from=2026-10-01&to={last}&basis=period', cash_endpoint)}
        api.prefix = destination
        malformed = deepcopy(backup)
        malformed['payload']['living_records_v4'][-1]['revision'] = 99
        malformed['sha256'] = schema_migration.fingerprint(malformed['payload'])
        assert api.post('/api/v2/vault-backup/restore', json=malformed).status_code == 422
        assert ok(api.get('/api/v2/living-records')) == []
        ok(api.post('/api/v2/vault-backup/restore', json=backup), 201)
        restored = ok(api.get('/api/v2/vault-backup'))
        assert restored['schemaVersion'] == schema_migration.CURRENT_SCHEMA
        restored_source_tables = {table: restored['payload'][table] for table in backup['payload']}
        assert schema_migration.fingerprint(restored_source_tables) == backup['sha256']
        assert {path: ok(api.get(path)) for path in prior} == prior


def test_zero_plan_warns_only_for_unexplained_cash_after_investment_transfer_reversal(tmp_path, clock, monkeypatch):
    first, transfer_day, last = '2026-08-29', '2026-08-30', '2026-08-31'

    class FixtureDate(date):
        @classmethod
        def today(cls):
            return cls.fromisoformat(last)

    monkeypatch.setattr(ledger_repository, 'date', FixtureDate)
    with client(tmp_path) as api:
        configure(api)
        clock.instant = clock.instant.replace(day=31)
        complete(api, first, '1000')
        complete(api, last, '950')
        create_and_post(api, {'id': 'funding', 'date': transfer_day, 'description': 'Fixture funding',
                              'tags': ['personal-transfer:out:CNY'], 'balancingCommodityCode': 'CNY',
                              'postings': [{'id': 'funding-1', 'accountId': 'pool', 'side': 'debit', 'units': '100', 'commodityCode': 'CNY'},
                                           {'id': 'funding-2', 'accountId': 'capital', 'side': 'credit', 'units': '100', 'commodityCode': 'CNY'}]})
        reversal = ok(api.post('/api/v2/journal-entries/funding/reverse'), 201)
        funding = movement(transfer_day, 'bridge-out', '100', kind='investment-transfer', link='funding')
        returned = movement(last, 'bridge-in', '100', kind='investment-transfer', direction='in', link=reversal['id'])
        expense = movement(last, 'expense', '50')
        endpoint = '/api/v2/living-cash-windows/' + last
        window = ok(api.get(endpoint))
        assert submit_cash(api, window, [funding, {**returned, 'link': 'funding'}, expense]).status_code == 422
        ok(submit_cash(api, window, [funding, returned, expense]))
        cash = get_review(api, 'record', last, last)['cash']
        assert cash['actualInflow'] == '0' and cash['actualOutflow'] == '50'
        assert cash['zeroPlan'] and cash['warning'] and cash['errorPercent'] is None
        ok(submit_cash(api, ok(api.get(endpoint)), [funding, returned, {**expense, 'unplanned': True}],
                       reason='Verified unplanned expense on fixture statement'))
        cash = get_review(api, 'record', last, last)['cash']
        assert not cash['warning'] and cash['errorPercent'] == '0'


def test_overview_chart_excludes_a_linked_asset_on_the_record_where_scope_changed(tmp_path, clock):
    first, last = '2026-08-29', '2026-08-31'
    with client(tmp_path) as api:
        configure(api)
        clock.instant = clock.instant.replace(day=31)
        complete(api, first, '1000')
        ok(api.post('/api/v2/non-financial-assets', json={
            'id': 'property', 'name': 'Fixture property', 'assetType': 'property', 'currency': 'CNY',
            'purchasedDate': last, 'purchaseCost': '400', 'ownerPartyId': 'owner', 'linkedAccountId': 'wallet',
        }), 201)
        complete(api, last, '1000')
        result = get_review(api, 'record', last, last, 'overview-comparison')
        assert result['movement']['balance']['coverage'] == 'scope-changed'
        history = result['history']
        series = {row['id']: row['points'] for row in history['series']}
        assert series['living:wallet'] == ['1000', None]
        assert series['living-balance:total'] == ['1000', '0']
        assert result['living']['balance']['knownSubtotal'] == '0'


def test_overview_asset_cutoff_does_not_count_a_new_link_twice(tmp_path, clock):
    with client(tmp_path) as api:
        configure(api)
        clock.instant = clock.instant.replace(day=31)
        first, last = '2026-08-29', '2026-08-31'
        complete(api, first, '100')
        ok(api.post('/api/v2/non-financial-assets', json={
            'id': 'property', 'name': 'Fixture property', 'assetType': 'property', 'currency': 'CNY',
            'purchasedDate': '2026-08-30', 'purchaseCost': '400', 'ownerPartyId': 'owner',
            'linkedAccountId': 'wallet', 'ownershipShare': '0.5',
        }), 201)
        ok(api.post('/api/v2/monthly-observations', json={
            'id': 'valuation', 'subjectId': 'property', 'month': '2026-08', 'kind': 'valuation',
            'amount': '100', 'currency': 'CNY', 'confirmed': True, 'source': 'Synthetic appraisal',
        }), 201)

        before = get_review(api, 'period', first, first, 'overview-comparison')
        assert before['living']['totalAssets']['knownSubtotal'] == '100'
        pending = get_review(api, 'period', first, '2026-08-30', 'overview-comparison')
        assert pending['living']['totalAssets']['missingValuations'] == 1
        assert not pending['living']['totalAssets']['complete']
        for basis in ('period', 'record'):
            result = get_review(api, basis, first, last, 'overview-comparison')
            assert result['living']['balance']['knownSubtotal'] == '100'
            assert result['living']['totalAssets'] == {'knownSubtotal': '50', 'complete': True,
                                                      'missingValuations': 0, 'valuationMonths': ['2026-08']}
            assert result['formulas']['livingAssets'] == 'Fixture property valuation × ownership share'


@pytest.mark.parametrize('opening', ['pending', 'missing', 'same-day', 'linked', 'zero'])
def test_overview_mixed_delta_requires_a_comparable_earlier_opening(tmp_path, clock, opening):
    close_day = '2026-08-31'
    with client(tmp_path) as api:
        configure(api)
        clock.instant = clock.instant.replace(day=31)
        if opening == 'missing':
            ok(api.post('/api/v2/financial-accounts', json={
                'id': 'reserve', 'code': 'reserve', 'name': 'Fixture reserve', 'type': 'asset',
                'segment': 'living', 'balanceSource': 'monthly_snapshot',
                'allowedCommodityCodes': ['CNY'], 'ownerPartyId': 'owner',
            }), 201)
        for day, amount, confirmed in [
            *([('2026-08-29', '20', True)] if opening == 'pending' else []),
            (close_day if opening == 'same-day' else '2026-08-30',
             '0' if opening == 'zero' else '15.75', opening != 'pending'),
        ]:
            ok(api.post('/api/v2/balance-records', json={
                'id': f'earlier-{day}', 'subjectId': 'wallet', 'observedDate': day, 'currency': 'CNY',
                'amount': amount, 'source': 'Fixture statement', 'confirmed': confirmed,
            }), 201)
        ok(api.post('/api/v2/monthly-observations', json={
            'id': 'earlier-loan', 'subjectId': 'loan', 'month': '2026-07', 'kind': 'balance',
            'currency': 'CNY', 'amount': '450', 'source': 'Fixture statement', 'confirmed': True,
        }), 201)
        if opening == 'linked':
            ok(api.post('/api/v2/non-financial-assets', json={
                'id': 'property', 'name': 'Fixture property', 'assetType': 'property', 'currency': 'CNY',
                'purchasedDate': close_day, 'purchaseCost': '400', 'ownerPartyId': 'owner', 'linkedAccountId': 'wallet',
            }), 201)
        if opening == 'missing':
            save_balance(api, close_day, 'reserve', '12')
        complete(api, close_day, '0' if opening == 'zero' else '70')
        for basis in ('period', 'record'):
            result = get_review(api, basis, close_day, close_day, 'overview-comparison')
            mixed = result['earlierToPublished']
            assert mixed['liabilities']['delta'] == '50'
            if opening == 'zero':
                assert mixed['balance']['delta'] == mixed['balance']['opening']['knownSubtotal'] == '0'
            else:
                assert 'balance' not in mixed
            if opening == 'missing':
                retained = result['retainedLiving']['balance']['closing']
                assert retained['knownSubtotal'] == '15.75' and not retained['complete']
            assert result['movement']['balance']['delta'] is None
            assert result['movement']['liabilities']['statistics']['count'] == 0


def test_overview_period_range_uses_nearest_in_range_living_samples_and_discrete_chart(tmp_path, clock):
    with client(tmp_path) as api:
        configure(api)
        for account, amounts in [('wallet', ['3200', '3400', '3600', '3900']),
                                 ('loan', ['900', '850', '800', '750'])]:
            for day, amount in zip(('2026-10-30', '2026-11-01', '2026-11-18', '2026-11-20'), amounts):
                ok(api.post('/api/v2/balance-records', json={
                    'id': f'{account}-{day}', 'subjectId': account, 'observedDate': day, 'currency': 'CNY',
                    'amount': amount, 'source': 'Fixture statement', 'confirmed': True,
                }), 201)

        result = get_review(api, 'period', '2026-10-31', '2026-11-19', 'overview-comparison')
        boundary = result['rangeLiving']['balance']
        assert boundary['openingSource'] == boundary['closingSource'] == 'earlier'
        assert (boundary['opening']['earliestDate'], boundary['opening']['knownSubtotal']) == ('2026-11-01', '3400')
        assert (boundary['closing']['lastDate'], boundary['closing']['knownSubtotal']) == ('2026-11-18', '3600')
        assert boundary['delta'] == '200'
        liability = result['rangeLiving']['liabilities']
        assert (liability['opening']['earliestDate'], liability['opening']['knownSubtotal']) == ('2026-11-01', '850')
        assert (liability['closing']['lastDate'], liability['closing']['knownSubtotal']) == ('2026-11-18', '800')
        assert liability['delta'] == '-50'

        chart = result['periodChartHistory']
        assert chart['basis'] == 'period-discrete-samples'
        assert chart['dates'] == ['2026-11-01', '2026-11-18']
        series = {row['id']: row for row in chart['series']}
        assert series['living-balance:total']['points'] == ['3400', '3600']
        assert series['living-liability:total']['points'] == ['850', '800']
        assert series['living-balance:total']['sampled'] == [True, True]
        assert all(len(row['points']) == len(chart['dates']) for row in chart['series'])


def test_overview_period_total_assets_follow_selected_sample_edges(tmp_path, clock):
    with client(tmp_path) as api:
        configure(api)
        ok(api.post('/api/v2/non-financial-assets', json={
            'id': 'property', 'name': 'Fixture property', 'assetType': 'property', 'currency': 'CNY',
            'purchasedDate': '2026-10-01', 'purchaseCost': '400', 'ownerPartyId': 'owner',
        }), 201)
        ok(api.post('/api/v2/monthly-observations', json={
            'id': 'property-value', 'subjectId': 'property', 'month': '2026-10', 'kind': 'valuation',
            'amount': '600', 'currency': 'CNY', 'source': 'Fixture appraisal', 'confirmed': True,
        }), 201)
        for day, amount in [('2026-10-30', '3200'), ('2026-11-01', '3400'),
                            ('2026-11-18', '3600'), ('2026-11-20', '3900')]:
            ok(api.post('/api/v2/balance-records', json={
                'id': 'wallet-' + day, 'subjectId': 'wallet', 'observedDate': day, 'currency': 'CNY',
                'amount': amount, 'source': 'Fixture statement', 'confirmed': True,
            }), 201)

        result = get_review(api, 'period', '2026-10-31', '2026-11-19', 'overview-comparison')
        assets = result['rangeTotalAssets']
        assert (assets['openingDate'], assets['closingDate']) == ('2026-11-01', '2026-11-18')
        assert assets['opening']['knownSubtotal'] == '4000'
        assert assets['closing']['knownSubtotal'] == '4200'
        assert assets['delta'] == '200'
        assert result['living']['assetValuations']['knownSubtotal'] == '600'
        assert result['living']['assetValuations']['delta'] == '0'

        ok(api.post('/api/v2/monthly-observations', json={
            'id': 'property-value-next', 'subjectId': 'property', 'month': '2026-11', 'kind': 'valuation',
            'amount': '650', 'currency': 'CNY', 'source': 'Fixture appraisal', 'confirmed': True,
        }), 201)
        result = get_review(api, 'period', '2026-10-31', '2026-11-30', 'overview-comparison')
        assert result['rangeTotalAssets']['closingDate'] == '2026-11-20'
        assert result['living']['assetValuations']['knownSubtotal'] == '650'
        assert result['living']['assetValuations']['delta'] == '50'


def test_overview_period_range_does_not_invent_missing_boundary_coverage(tmp_path, clock):
    with client(tmp_path) as api:
        configure(api)
        ok(api.post('/api/v2/financial-accounts', json={
            'id': 'reserve', 'code': 'reserve', 'name': 'Fixture reserve', 'type': 'asset',
            'segment': 'living', 'balanceSource': 'monthly_snapshot',
            'allowedCommodityCodes': ['CNY'], 'ownerPartyId': 'owner',
        }), 201)
        for account, day, amount in [
            ('wallet', '2026-11-01', '100'), ('wallet', '2026-11-18', '150'),
            ('reserve', '2026-11-18', '50'),
        ]:
            ok(api.post('/api/v2/balance-records', json={
                'id': f'{account}-{day}', 'subjectId': account, 'observedDate': day, 'currency': 'CNY',
                'amount': amount, 'source': 'Fixture statement', 'confirmed': True,
            }), 201)

        result = get_review(api, 'period', '2026-10-31', '2026-11-19', 'overview-comparison')
        boundary = result['rangeLiving']['balance']
        assert boundary['opening']['knownSubtotal'] == '100'
        assert boundary['opening']['complete'] is False
        assert boundary['closing']['knownSubtotal'] == '200'
        assert boundary['closing']['complete'] is True
        assert boundary['delta'] is None

        no_samples = ok(api.get('/api/v2/reports/overview-comparison?from=2026-10-30&to=2026-10-30&basis=period'))
        currency = next(row for row in no_samples['currencies'] if row['currency'] == 'CNY')
        assert currency['rangeLiving'] is None
        assert currency['periodChartHistory']['dates'] == []
        assert currency['periodChartHistory']['series'] == []


def test_overview_period_range_uses_first_and_last_published_records_inside_window(tmp_path, clock):
    with client(tmp_path) as api:
        configure(api)
        clock.instant = clock.instant.replace(month=11, day=21)
        for day, amount in [('2026-10-30', '3200'), ('2026-11-01', '3400'),
                            ('2026-11-18', '3600'), ('2026-11-20', '3900')]:
            complete(api, day, amount)

        result = get_review(api, 'period', '2026-10-31', '2026-11-19', 'overview-comparison')
        boundary = result['rangeLiving']['balance']
        assert boundary['openingSource'] == boundary['closingSource'] == 'published'
        assert (boundary['opening']['earliestDate'], boundary['opening']['knownSubtotal']) == ('2026-11-01', '3400')
        assert (boundary['closing']['lastDate'], boundary['closing']['knownSubtotal']) == ('2026-11-18', '3600')
        assert boundary['delta'] == '200'
        assert result['periodChartHistory']['dates'] == ['2026-11-01', '2026-11-18']


def test_overview_period_keeps_earlier_balance_boundary_when_published_account_scope_changes(tmp_path, clock):
    with client(tmp_path) as api:
        configure(api)
        predecessor = ok(api.get('/api/v2/financial-accounts'))
        wallet = next(item for item in predecessor if item['id'] == 'wallet')
        ok(api.put('/api/v2/financial-accounts/wallet', json={**wallet, 'endMonth': '2026-11'}))
        ok(api.post('/api/v2/financial-accounts', json={
            **wallet, 'id': 'wallet-successor', 'code': 'wallet-successor', 'name': 'Fixture successor wallet',
            'startMonth': '2026-12', 'endMonth': None, 'successorOf': 'wallet',
        }), 201)
        for account, amount in [('wallet', '5000'), ('loan', '900')]:
            ok(api.post('/api/v2/balance-records', json={
                'id': f'{account}-2026-11-01', 'subjectId': account, 'observedDate': '2026-11-01',
                'currency': 'CNY', 'amount': amount, 'source': 'Fixture statement', 'confirmed': True,
            }), 201)

        clock.instant = clock.instant.replace(month=12, day=6)
        save_balance(api, '2026-12-05', 'wallet-successor', '3100')
        draft = save_balance(api, '2026-12-05', 'loan', '500')
        ok(publish(api, '2026-12-05', draft), 201)

        result = get_review(api, 'period', '2026-10-31', '2026-12-05', 'overview-comparison')
        balance = result['rangeLiving']['balance']
        assert balance['openingSource'] == 'earlier'
        assert balance['closingSource'] == 'published'
        assert (balance['opening']['earliestDate'], balance['closing']['lastDate']) == ('2026-11-01', '2026-12-05')
        assert (balance['opening']['knownSubtotal'], balance['closing']['knownSubtotal']) == ('5000', '3100')
        assert balance['opening']['complete'] and balance['closing']['complete']
        assert balance['delta'] == '-1900', 'Overview compares the aggregate opening and closing balances'

        liabilities = result['rangeLiving']['liabilities']
        assert liabilities['openingSource'] == 'earlier'
        assert liabilities['closingSource'] == 'published'
        assert (liabilities['opening']['earliestDate'], liabilities['closing']['lastDate']) == ('2026-11-01', '2026-12-05')
        assert (liabilities['opening']['knownSubtotal'], liabilities['closing']['knownSubtotal']) == ('900', '500')
        assert liabilities['opening']['complete'] and liabilities['closing']['complete']
        assert liabilities['delta'] == '-400'


def test_investment_entry_comparison_and_vault_isolation(tmp_path, clock):
    day = '2026-08-30'
    with client(tmp_path) as api:
        configure(api)
        owner_report = '/api/v2/reports/investment-monthly-summary?month=2026-08'
        for index, (observed, amount) in enumerate([('2026-08-29', '100'), (day, '50'), (day, '25')]):
            identifier = f'fixture-{index}'
            create_and_post(api, {'id': identifier, 'date': observed, 'description': identifier, 'balancingCommodityCode': 'CNY',
                                  'postings': [{'id': identifier + '-1', 'accountId': 'pool', 'side': 'debit', 'units': amount, 'commodityCode': 'CNY'},
                                               {'id': identifier + '-2', 'accountId': 'capital', 'side': 'credit', 'units': amount, 'commodityCode': 'CNY'}]})
        investment = ok(api.get(owner_report))
        report = get_review(api, 'record', day, day, 'overview-comparison')
        cash = report['movement']['investmentCash']
        assert (cash['opening'], cash['closing'], cash['delta'], cash['statistics']['sampleVariance']) == ('150', '175', '25', '312.5')
        series = next(row for row in report['history']['series'] if row['id'] == 'investment-cash:total')
        assert series['points'] == ['100', '150', '175']
        assert report['history']['dates'] == ['2026-08-29', day, day]
        period = get_review(api, 'period', '2026-08-28', day, 'overview-comparison')['movement']['investmentCash']
        assert (period['delta'], period['statistics']['sampleVariance']) == ('175', '312.5')
        ranged = get_review(api, 'period', '2026-08-29', day, 'overview-comparison')
        assert ranged['rangeInvestmentCash'] == {
            'openingDate': '2026-08-29', 'closingDate': day, 'opening': '100', 'closing': '175', 'delta': '75',
        }
        cash_series = next(row for row in ranged['periodChartHistory']['series'] if row['id'] == 'investment-cash:total')
        assert cash_series['points'] == ['100', '175'] and cash_series['sampled'] == [True, True]
        assert ranged['periodChartHistory']['dates'] == ['2026-08-29', day]
        close = '/api/v2/reports/personal-balance-sheet?month=2026-08'
        revision = ok(api.get(close))['revision']
        clock.instant = clock.instant.replace(day=31)
        living = complete(api, day, '100')
        assert ok(api.get(owner_report)) == investment
        assert ok(api.get(close))['revision'] == revision
        source = api.prefix
        target = ok(api.post('/api/v3/workspaces', json={'displayName': 'Fixture two', 'kind': 'sandbox'}), 201)
        api.prefix = '/api/v3/workspaces/' + target['id']
        configure(api)
        assert ok(api.get('/api/v2/living-records')) == []
        assert api.get(f"/api/v2/living-records/{living['id']}").status_code == 404
        assert ok(api.get('/api/v2/cf-plan-versions'))['currentVersion'] == 1
        token = api.post('/api/v3/access-tokens', json={'name': 'Fixture scope', 'workspaceIds': [target['id']],
                                                       'scopes': ['ledger:read', 'ledger:write']}).json()['token']
        auth = {'Authorization': f'Bearer {token}'}
        assert api.get('/api/v2/living-records', headers=auth).status_code == 403
        assert api.get('/api/v2/cf-plan-versions', headers=auth).status_code == 403
        assert api.post('/api/v2/cf-plans/confirm', headers=auth, json={
            'expectedVersion': 1, 'add': [plan()], 'edit': [], 'remove': [],
        }).status_code == 403
        assert api.get(source + '/health', headers=auth).status_code == 404
        assert api.get(source + '/living-records').json()['data'][0]['id'] == living['id']


def test_schema_three_copy_adds_only_new_state(tmp_path, clock):
    source, target = tmp_path / 'schema3.sqlite3', tmp_path / 'schema4.sqlite3'
    connection = sqlite3.connect(source, isolation_level=None)
    connection.row_factory = sqlite3.Row
    schema = Path(schema_migration.__file__).with_name('schema.sql')
    connection.executescript(schema.read_text(encoding='utf-8'))
    with transaction(connection):
        schema_migration.upgrade(connection)
    ledger = LedgerRepository(connection)
    from finance_core.models_v2 import Commodity
    ledger.save_commodity(Commodity(code='CNY', kind='currency', scale=2, name='Fixture CNY'), create=True)
    ledger.save_monthly_plan(MonthlyPlanV2.model_validate(plan()), create=True)
    from finance_core.personal_finance_snapshot import PersonalFinanceSnapshot
    revision = schema_migration.fingerprint(PersonalFinanceSnapshot(connection).state('2026-08'))
    original = ledger.create_backup(format_version=3)
    connection.close()
    assert schema_migration.migrate_copy(source)['fromSchema'] == 3
    receipt = schema_migration.migrate_copy(source, target, real_data_approved=True, writers_stopped=True)
    assert receipt['toSchema'] == 4
    with connect(source) as before, connect(target) as after:
        assert schema_migration.schema_version(before) == 3
        assert schema_migration.fingerprint(PersonalFinanceSnapshot(after).state('2026-08')) == revision
        assert LedgerRepository(before).create_backup(format_version=3)['sha256'] == original['sha256']
        assert plan_history.history(after)[0]['version'] == 1
        assert plan_history.stored_plans(after)[0].amount == '1000'
