from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from finance_core.app_v3 import create_app
from finance_core.models_v2 import MonthlyPlanV2
from finance_core.overview import overview, sample_statistics


def account(identifier, segment, kind, currency, subtype=''):
    return {'id': identifier, 'code': identifier, 'name': identifier, 'segment': segment,
            'type': kind, 'subtype': subtype, 'balanceSource': 'monthly_snapshot' if segment == 'living' else 'ledger',
            'allowedCommodityCodes': [currency], 'startMonth': None, 'endMonth': None}


def observation(identifier, subject, day, amount, *, currency='USD', confirmed=True, supersedes=None):
    return {'id': identifier, 'subjectId': subject, 'observedDate': day, 'recordedAt': day + 'T12:00:00Z',
            'currency': currency, 'amount': amount, 'confirmed': confirmed, 'supersedes': supersedes}


def fixture():
    cash = account('cash', 'investment', 'asset', 'USD', 'cash')
    income = account('income', 'investment', 'income', 'USD')
    living = account('living', 'living', 'asset', 'USD')
    living_eur = account('living-eur', 'living', 'asset', 'EUR')
    entries = [
        {'id': 'j1', 'date': '2026-01-02', 'posted_at': '2026-01-02T01:00:00Z', 'description': 'First', 'balancing_commodity_code': 'USD'},
        {'id': 'j2', 'date': '2026-02-02', 'posted_at': '2026-02-02T01:00:00Z', 'description': 'Second', 'balancing_commodity_code': 'USD'},
    ]
    postings = []
    for entry, amount in zip(entries, ('100', '50')):
        for subject, side in (('cash', 'debit'), ('income', 'credit')):
            postings.append({'entry_id': entry['id'], 'account_id': subject, 'commodity_code': 'USD',
                             'side': side, 'units': amount, 'valuation_amount': amount})
    state = {'accounts': [cash, income, living, living_eur], 'commodities': [
        {'code': 'USD', 'kind': 'currency', 'scale': 2}, {'code': 'EUR', 'kind': 'currency', 'scale': 2}],
        'entries': entries, 'postings': postings, 'lots': [], 'movements': [], 'quotes': []}
    records = [observation('old', 'living', '2026-01-01', '10'),
               observation('new', 'living', '2026-02-01', '15'),
               observation('old-eur', 'living-eur', '2026-01-01', '1000', currency='EUR')]
    plan = MonthlyPlanV2(id='rent', name='Rent', kind='expense', amount='12.5', commodityCode='USD',
                         category='home', recurringMonthly=True, dayOfMonth=15, startDate='2026-01-15')
    return state, records, [plan]


def test_overview_separates_currencies_and_actuals_from_plans():
    state, records, plans = fixture()
    result = overview(date(2026, 1, 1), date(2026, 2, 28), state, records, plans)
    eur, usd = result['currencies']
    assert [eur['currency'], usd['currency']] == ['EUR', 'USD']
    assert eur['living']['assets']['knownSubtotal'] == '1000'
    assert eur['investment']['cashBalance'] is None
    assert usd['plans'] == {'inflow': '0', 'outflow': '25', 'net': '-25', 'count': 2, 'previousChange': None}
    assert usd['living']['assets']['knownSubtotal'] == '15'
    assert usd['living']['assets']['lastChange'] == '5'
    assert usd['living']['largest'] == {'name': 'living', 'date': '2026-02-01', 'amount': '15', 'type': 'asset'}
    assert usd['investment']['cashBalance'] == '150'
    assert usd['investment']['lastCashChange'] == '50'
    assert usd['investment']['largest'] == {'name': 'First', 'date': '2026-01-02', 'amount': '100'}
    assert usd['investment']['statistics'] == {'count': 2, 'sum': '150', 'mean': '75', 'sampleVariance': '1250'}
    assert result['performance'] == {'sharpe': None, 'treynor': None}


def test_range_corrections_and_missing_balances_never_become_zero():
    state, records, plans = fixture()
    state['accounts'].append(account('missing', 'living', 'asset', 'USD'))
    records.append(observation('correction', 'living', '2026-02-01', '17', supersedes='new'))
    result = overview(date(2026, 2, 1), date(2026, 2, 15), state, records, plans)
    usd = next(row for row in result['currencies'] if row['currency'] == 'USD')
    assert usd['living']['assets']['knownSubtotal'] == '17'
    assert not usd['living']['assets']['complete']
    assert usd['living']['assets']['lastChange'] is None
    assert usd['living']['assetStatistics']['count'] == 1
    assert usd['living']['assetStatistics']['sampleVariance'] is None
    assert usd['investment']['largest']['amount'] == '50'
    assert usd['plans']['outflow'] == '12.5'


def test_multi_currency_living_account_keeps_balances_and_changes_separate():
    state, records, plans = fixture()
    state['accounts'] = [item for item in state['accounts'] if item['id'] != 'living-eur']
    next(item for item in state['accounts'] if item['id'] == 'living')['allowedCommodityCodes'].append('EUR')
    records = [item for item in records if item['subjectId'] != 'living-eur']
    records.extend([observation('eur-old', 'living', '2026-01-01', '900', currency='EUR'),
                    observation('eur-new', 'living', '2026-02-01', '1000', currency='EUR')])
    result = overview(date(2026, 1, 1), date(2026, 2, 28), state, records, plans)
    eur, usd = result['currencies']
    assert eur['living']['assets']['knownSubtotal'] == '1000'
    assert eur['living']['assets']['lastChange'] == '100'
    assert usd['living']['assets']['knownSubtotal'] == '15'
    assert usd['living']['assets']['lastChange'] == '5'


def test_delta_compares_the_same_whole_account_set_not_the_last_updated_account():
    state, records, plans = fixture()
    state['accounts'].append(account('savings', 'living', 'asset', 'USD'))
    records.extend([observation('s1', 'savings', '2026-01-03', '100'),
                    observation('s2', 'savings', '2026-01-31', '40')])
    usd = overview(date(2026, 1, 1), date(2026, 2, 28), state, records, plans)['currencies'][1]
    assert usd['living']['balance']['knownSubtotal'] == '55'
    # Last-updated account rose by 5, but the whole comparable set fell by 55.
    assert usd['living']['balance']['lastChange'] == '-55'
    assert usd['living']['assets']['lastChange'] == '-55'
    assert usd['formulas']['livingBalance'] == 'living + savings'
    assert usd['formulas']['livingBalanceDelta'] == '(living latest + savings latest) − (living previous + savings previous)'
    records.append(observation('s3', 'savings', '2026-02-03', '30', confirmed=False))
    usd = overview(date(2026, 1, 1), date(2026, 2, 28), state, records, plans)['currencies'][1]
    assert not usd['living']['balance']['complete']
    assert usd['living']['balance']['lastChange'] is None


def test_total_assets_add_owned_valuations_without_linked_account_double_count_or_cost_fallback():
    state, records, plans = fixture()
    state['settings'] = {'reportingPartyId': 'owner'}
    for item in state['accounts']:
        item['ownerPartyId'] = 'owner'
    linked = account('property-balance', 'living', 'asset', 'USD') | {'ownerPartyId': 'owner'}
    state['accounts'].append(linked)
    records.append(observation('p1', linked['id'], '2026-02-01', '100'))
    state['assets'] = [
        {'id': 'bike', 'name': 'Bicycle', 'currency': 'USD', 'purchasedDate': '2025-01-01',
         'ownerPartyId': 'owner', 'ownershipShare': '0.5', 'purchaseCost': '300'},
        {'id': 'property', 'name': 'Property', 'currency': 'USD', 'purchasedDate': '2025-01-01',
         'ownerPartyId': 'owner', 'ownershipShare': '1', 'purchaseCost': '400', 'linkedAccountId': linked['id']},
        {'id': 'other', 'name': 'Other owner asset', 'currency': 'USD', 'purchasedDate': '2025-01-01',
         'ownerPartyId': 'other', 'ownershipShare': '1', 'purchaseCost': '900'},
    ]
    state['observations'] = [
        {'id': 'b1', 'kind': 'valuation', 'subjectId': 'bike', 'month': '2026-01', 'amount': '20', 'confirmed': True},
        {'id': 'b2', 'kind': 'valuation', 'subjectId': 'bike', 'month': '2026-02', 'amount': '200', 'confirmed': True},
        {'id': 'p1', 'kind': 'valuation', 'subjectId': 'property', 'month': '2026-01', 'amount': '100', 'confirmed': True},
    ]
    usd = overview(date(2026, 2, 1), date(2026, 2, 15), state, records, plans)['currencies'][1]
    assert usd['living']['assets']['knownSubtotal'] == '115'  # Legacy account-only field stays compatible.
    assert usd['living']['balance']['knownSubtotal'] == '15'
    assert usd['living']['totalAssets'] == {'knownSubtotal': '125', 'complete': True,
                                            'missingValuations': 0, 'valuationMonths': ['2026-01']}
    assert usd['living']['assetValuations']['knownSubtotal'] == '110'
    assert usd['formulas']['livingAssets'] == 'living + Bicycle valuation × ownership share + Property valuation × ownership share'
    assert all(item['name'] != linked['name'] for item in usd['history']['series'])
    state['observations'][2]['confirmed'] = False
    usd = overview(date(2026, 2, 1), date(2026, 2, 15), state, records, plans)['currencies'][1]
    assert usd['living']['totalAssets']['knownSubtotal'] == '25'
    assert usd['living']['assetValuations']['knownSubtotal'] == '10'
    assert not usd['living']['assetValuations']['complete']
    assert usd['living']['totalAssets']['missingValuations'] == 1
    assert not usd['living']['totalAssets']['complete']
    assert '400' not in usd['formulas']['livingAssets']


def test_history_has_exact_account_and_total_series_disclosed_gaps_and_currency_local_shares():
    state, records, plans = fixture()
    state['accounts'].append(account('unused-cash', 'investment', 'asset', 'USD', 'cash'))
    state['accounts'].append(account('savings', 'living', 'asset', 'USD'))
    records.extend([observation('s1', 'savings', '2026-01-10', '45'),
                    observation('s2', 'savings', '2026-02-10', '5', confirmed=False)])
    usd = overview(date(2026, 1, 1), date(2026, 2, 28), state, records, plans)['currencies'][1]
    history = usd['history']
    series = {item['id']: item for item in history['series']}
    at = history['dates'].index
    assert series['living-balance:total']['points'][at('2026-01-01')] is None
    assert series['living-balance:total']['points'][at('2026-01-10')] == '55'
    assert series['living-balance:total']['points'][at('2026-02-01')] == '60'
    assert series['living-balance:total']['points'][at('2026-02-10')] is None
    assert series['living:savings']['sharePercent'] is None
    assert series['investment:cash']['points'][-1] == usd['investment']['cashBalance'] == '150'
    assert series['investment:cash']['sharePercent'] == '100'
    assert series['investment:unused-cash']['sharePercent'] == '0'
    assert series['investment-cash:total']['points'][-1] == usd['investment']['cashBalance']
    assert usd['formulas']['planOutflow'] == 'Rent + Rent'
    assert usd['formulas']['investmentMean'] == '(First + Second) / n'
    records[-1]['confirmed'] = True
    usd = overview(date(2026, 1, 1), date(2026, 2, 28), state, records, plans)['currencies'][1]
    series = {item['id']: item for item in usd['history']['series']}
    assert series['living:living']['sharePercent'] == '75'
    assert series['living:savings']['sharePercent'] == '25'
    records[-1]['amount'] = '-5'
    usd = overview(date(2026, 1, 1), date(2026, 2, 28), state, records, plans)['currencies'][1]
    assert all(item.get('sharePercent') is None for item in usd['history']['series'] if item['segment'] == 'living')


def test_statistics_use_exact_decimal_input_and_refuse_invalid_ranges():
    values = [Decimal('99999999999999999999999999.01'), Decimal('99999999999999999999999999.03')]
    assert sample_statistics(values)['mean'] == '99999999999999999999999999.02'
    assert sample_statistics(values)['sampleVariance'] == '0.0002'
    tiny = sample_statistics([Decimal('0.000000000000000001'), Decimal('0')])
    assert tiny['sampleVariance'] == '0.0000000000000000000000000000000000005'
    state, records, plans = fixture()
    with pytest.raises(ValueError):
        overview(date(2026, 2, 1), date(2026, 1, 1), state, records, plans)
    with pytest.raises(ValueError):
        overview(date(1900, 1, 1), date(2026, 1, 1), state, records, plans)


def test_invalid_posted_date_blocks_investment_totals():
    state, records, plans = fixture()
    state['entries'][0]['date'] = 'invalid'
    result = overview(date(2026, 1, 1), date(2026, 2, 28), state, records, plans)
    usd = next(row for row in result['currencies'] if row['currency'] == 'USD')
    assert result['investmentStatus'] == 'blocked'
    assert usd['investment']['cashBalance'] is None
    assert usd['investment']['statistics'] is None
    assert usd['investment']['largest'] is None


def test_unconfirmed_classification_is_not_presented_as_a_confirmed_total():
    state, records, plans = fixture()
    next(item for item in state['accounts'] if item['id'] == 'living')['classificationConfirmed'] = False
    next(item for item in state['accounts'] if item['id'] == 'cash')['classificationConfirmed'] = False
    result = overview(date(2026, 1, 1), date(2026, 2, 28), state, records, plans)
    usd = next(row for row in result['currencies'] if row['currency'] == 'USD')
    assert not usd['living']['assets']['complete']
    assert usd['living']['assets']['knownSubtotal'] is None
    assert usd['living']['largest'] is None
    assert result['investmentStatus'] == 'blocked'
    assert usd['investment']['cashBalance'] is None


def test_ended_accounts_with_unsettled_balances_remain_a_visible_gap():
    state, records, plans = fixture()
    ended = account('ended', 'living', 'asset', 'USD')
    ended['endMonth'] = '2026-01'
    state['accounts'].append(ended)
    records.append(observation('ended-balance', 'ended', '2026-01-20', '25'))
    result = overview(date(2026, 1, 1), date(2026, 2, 28), state, records, plans)
    group = next(row for row in result['currencies'] if row['currency'] == 'USD')['living']['assets']
    assert group['knownSubtotal'] == '15'
    assert group['unresolvedAccounts'] == 1
    assert not group['complete']
    assert group['lastChange'] is None
    records.append(observation('ended-zero', 'ended', '2026-01-31', '0'))
    result = overview(date(2026, 1, 1), date(2026, 2, 28), state, records, plans)
    group = next(row for row in result['currencies'] if row['currency'] == 'USD')['living']['assets']
    assert group['unresolvedAccounts'] == 0
    assert group['complete']


def test_overview_api_is_owner_scoped_and_validates_dates(tmp_path):
    with TestClient(create_app(data_root=tmp_path / 'data', admin_token='synthetic')) as api:
        assert api.post('/api/v3/session', json={'adminToken': 'synthetic'}).status_code == 200
        workspace = api.post('/api/v3/workspaces', json={'displayName': 'Synthetic', 'kind': 'sandbox'}).json()['data']['id']
        path = f'/api/v3/workspaces/{workspace}/reports/overview'
        response = api.get(path, params={'from': '2026-01-01', 'to': '2026-02-28'})
        assert response.status_code == 200, response.text
        assert response.json()['workspaceId'] == workspace
        assert response.json()['data']['currencies'] == []
        assert api.get(path, params={'from': '2026-02-30', 'to': '2026-03-01'}).status_code == 422
        assert api.get(path, params={'from': '2026-03-01', 'to': '2026-02-01'}).status_code == 422
        loaded = api.post(f'/api/v3/workspaces/{workspace}/demo/load-synthetic',
                          params={'profile': 'economic-evidence', 'asOf': '2026-01-15'})
        assert loaded.status_code == 201, loaded.text
        result = api.get(path, params={'from': '2026-01-01', 'to': '2026-01-31'})
        assert result.status_code == 200, result.text
        row = result.json()['data']['currencies'][0]
        assert row['currency'] == 'CNY'
        assert row['living']['assets']['knownSubtotal'] == '500'
        assert row['living']['assets']['lastChange'] is None
        assert row['investment']['cashBalance'] == '10000'
        assert row['investment']['lastCashChange'] is None
        assert row['plans']['outflow'] == '200'
        for grant in (None, {'mode': 'all', 'itemIds': []}):
            payload = {'name': 'Synthetic reader', 'workspaceIds': [workspace], 'scopes': ['ledger:read']}
            if grant:
                payload['readGrant'] = grant
            token = api.post('/api/v3/access-tokens', json=payload).json()['token']
            denied = api.get(path, params={'from': '2026-01-01', 'to': '2026-01-31'},
                             headers={'Authorization': f'Bearer {token}'})
            assert denied.status_code == 403
        api.delete('/api/v3/session')
        assert api.get(path, params={'from': '2026-01-01', 'to': '2026-02-28'}).status_code == 401
