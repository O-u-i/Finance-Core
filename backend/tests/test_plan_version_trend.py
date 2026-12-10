from fastapi.testclient import TestClient

from finance_core.app_v3 import create_app


def test_plan_version_trend_replays_one_month_per_snapshot_without_fx(tmp_path):
    with TestClient(create_app(data_root=tmp_path / 'data', admin_token='synthetic-admin')) as api:
        assert api.post('/api/v3/session', json={'adminToken': 'synthetic-admin'}).status_code == 200
        workspace = api.post('/api/v3/workspaces', json={
            'displayName': 'Synthetic trend fixture', 'kind': 'sandbox',
        }).json()['data']
        root = f"/api/v3/workspaces/{workspace['id']}"
        for code in ('CNY', 'USD'):
            response = api.post(root + '/commodities', json={
                'code': code, 'kind': 'currency', 'scale': 2, 'name': f'Synthetic {code}',
            })
            assert response.status_code == 201, response.text

        legacy_shape = api.get(root + '/cf-plan-versions')
        assert legacy_shape.status_code == 200
        assert 'trend' not in legacy_shape.json()['data']

        rent = {
            'id': 'rent', 'name': 'Synthetic rent', 'kind': 'expense', 'amount': '0.10',
            'commodityCode': 'CNY', 'category': 'Home', 'recurringMonthly': True,
            'repeatEveryMonths': 1, 'dayOfMonth': 5, 'startDate': '2026-01-01', 'note': '',
        }
        response = api.post(root + '/cf-plans?expectedVersion=1', json=rent)
        assert response.status_code == 201, response.text
        salary = {
            'id': 'salary', 'name': 'Synthetic salary', 'kind': 'income', 'amount': '0.30',
            'commodityCode': 'USD', 'category': 'Work', 'recurringMonthly': True,
            'repeatEveryMonths': 1, 'dayOfMonth': 15, 'startDate': '2026-01-01', 'note': '',
        }
        assert api.post(root + '/cf-plans?expectedVersion=2', json=salary).status_code == 201
        assert api.put(root + '/cf-plans/rent?expectedVersion=3', json={**rent, 'amount': '0.20'}).status_code == 200
        assert api.delete(root + '/cf-plans/rent?expectedVersion=4').status_code == 200

        total = api.get(root + '/cf-plan-versions?month=2026-12&currency=CNY')
        assert total.status_code == 200, total.text
        trend = total.json()['data']['trend']
        assert trend['month'] == '2026-12'
        assert trend['currencies'] == ['CNY', 'USD']
        assert trend['currency'] == 'CNY'
        assert [(point['version'], point['effectiveDate']) for point in trend['versions']] == [
            (1, total.json()['data']['versions'][-1]['effectiveDate']),
            (2, total.json()['data']['versions'][-2]['effectiveDate']),
            (3, total.json()['data']['versions'][-3]['effectiveDate']),
            (4, total.json()['data']['versions'][-4]['effectiveDate']),
            (5, total.json()['data']['versions'][-5]['effectiveDate']),
        ]
        cash = trend['series'][0]
        assert cash == {'id': 'total', 'name': 'Total', 'inflow': [None, '0', '0', '0', '0'],
                        'outflow': [None, '0.1', '0.1', '0.2', '0'], 'net': [None, '-0.1', '-0.1', '-0.2', '0']}

        category = api.get(root + '/cf-plan-versions?month=2026-12&currency=CNY&dimension=category')
        assert category.status_code == 200, category.text
        assert category.json()['data']['trend']['series'] == [
            {'id': 'category:Home', 'name': 'Home', 'inflow': [None, '0', '0', '0', '0'],
             'outflow': [None, '0.1', '0.1', '0.2', '0'], 'net': [None, '-0.1', '-0.1', '-0.2', '0']},
        ]

        by_plan = api.get(root + '/cf-plan-versions?month=2026-12&currency=USD&dimension=plan')
        assert by_plan.status_code == 200, by_plan.text
        usd_trend = by_plan.json()['data']['trend']
        assert usd_trend['currency'] == 'USD'
        assert usd_trend['series'] == [
            {'id': 'plan:salary', 'name': 'Synthetic salary', 'inflow': [None, None, '0.3', '0.3', '0.3'],
             'outflow': [None, None, '0', '0', '0'], 'net': [None, None, '0.3', '0.3', '0.3']},
        ]

        invalid_currency = api.get(root + '/cf-plan-versions?month=2026-12&currency=EUR')
        assert invalid_currency.status_code == 422
        missing_month = api.get(root + '/cf-plan-versions?dimension=category')
        assert missing_month.status_code == 422
