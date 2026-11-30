from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
import json

import httpx
import pytest
from test_frag_plugin_artifact import adapter, configured
from test_reader_access import owner_client
from test_v3 import create_workspace, seed_holding

from finance_core.portfolio_review_contract import canonical


def candidate(wid, *, reconciliation='c', as_of='2026-09-30'):
    return canonical({
        'schema_version': 1, 'contract': 'pl-nonaccounting-review-summary-v1', 'recipient': 'Finance Core',
        'pl_target_version': '0.6.0', 'vault': wid, 'plan_sha256': 'a' * 64, 'protocol_sha256': 'b' * 64,
        'reconciliation_sha256': reconciliation * 64, 'as_of': as_of, 'checkpoints': 2,
        'counts': {'pending': 1, 'missing': 0, 'needs-evidence': 0, 'reconciled': 1},
        'deposit_divergences': 1, 'fc_gap_checkpoints': 1, 'unresolved_fc_gap_checkpoints': 0,
        'limits': ['non-accounting', 'no-pnl', 'no-holdings', 'human-attestations', 'no-orders'],
    }, summary=True)


def approval(api, base, raw, *, holdings=None, gains=None, start='2026-09-01', want=201, **kwargs):
    response = api.post(base + '/approvals', json={
        'summary': raw.decode(), 'approvedSha256': sha256(raw).hexdigest(), 'fromDate': start,
        'holdingAccountIds': holdings or ['investment'], 'realizedAccountIds': ['gain'] if gains is None else gains,
    }, **kwargs)
    assert response.status_code == want
    if want == 201:
        assert response.headers['Cache-Control'] == 'no-store'
        return response.json()['data']


def bearer(token):
    return {'Authorization': 'Bearer ' + token}


def deliver(api, base, raw, token, checksum=None):
    headers = {'Content-Type': 'application/json', 'X-FC-Approved-SHA256': checksum or sha256(raw).hexdigest()}
    if token:
        headers.update(bearer(token))
    return api.post(base, content=raw, headers=headers)


def grant(api, wid, mode, items=()):
    response = api.post('/api/v3/access-tokens', json={
        'name': 'Synthetic reader', 'workspaceIds': [wid], 'scopes': ['ledger:read'],
        'readGrant': {'mode': mode, 'itemIds': list(items)},
    })
    assert response.status_code == 201
    return response.json()


def test_exact_owner_approval_separate_receipt_and_idempotent_concurrent_delivery(tmp_path):
    with owner_client(tmp_path) as api:
        wid = create_workspace(api)['id']
        other = create_workspace(api, 'Other sandbox')['id']
        seed_holding(api, wid)
        prefix = f'/api/v3/workspaces/{wid}'
        base = prefix + '/portfolio-reviews'
        before = api.get(prefix + '/world').json()['data']
        raw, changed = candidate(wid), candidate(wid, reconciliation='d')
        reader = grant(api, wid, 'selected', ['report:economic-evidence'])['token']
        approval(api, base, raw, headers=bearer(reader), want=403)
        approval(api, base, raw, holdings=['gain'], want=422)
        approval(api, base, raw, gains=['cash'], want=422)
        auth = approval(api, base, raw)
        token = auth['token']
        claims = api.get('/api/v3/access-token-self', headers=bearer(token)).json()['data']
        assert claims['workspaceIds'] == [wid] and claims['scopes'] == ['portfolio-review:deliver']
        assert api.get(prefix + '/holdings', headers=bearer(token)).status_code == 403
        assert deliver(api, base, raw, None).status_code == 403
        assert deliver(api, base, raw, reader).status_code == 403
        assert deliver(api, base, changed, token).status_code == 403
        assert deliver(api, base, raw + b' ', token, auth['requestSha256']).status_code == 422
        assert deliver(api, base, raw + b' ' * 8192, token).status_code == 413
        assert deliver(api, base, raw.replace(b'{\n', b'{\n  "schema_version": 1,\n', 1), token).status_code == 422
        assert deliver(api, base, canonical(json.loads(raw) | {'holdings': []}, summary=True), token).status_code == 422
        assert deliver(api, f'/api/v3/workspaces/{other}/portfolio-reviews', raw, token).status_code == 404
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: deliver(api, base, raw, token), range(4)))
        assert all(r.status_code == 200 and r.headers['X-FC-Workspace-ID'] == wid for r in results)
        assert all(r.json() == results[0].json() for r in results)
        receipt = results[0].json()['data']
        assert receipt['requestSha256'] == sha256(raw).hexdigest() and receipt['planSha256'] == 'a' * 64
        readback = base + '/' + receipt['id']
        assert api.get(readback, headers=bearer(token)).json() == results[0].json()
        assert api.get(readback, headers=bearer(reader)).status_code == 403
        approval(api, base, raw, holdings=['cash'], want=409)
        second = approval(api, base, changed)
        assert api.get(readback, headers=bearer(second['token'])).status_code == 404
        assert deliver(api, base, changed, second['token']).json()['data']['id'] != receipt['id']
        assert api.post('/api/v3/access-tokens/' + auth['tokenId'] + '/revoke').status_code == 200
        assert api.get(readback, headers=bearer(token)).status_code == 401
        assert deliver(api, base, raw, token).status_code == 401
        assert api.get(readback).json()['data'] == receipt
        assert api.get(prefix + '/world').json()['data'] == before


def post(api, prefix, identity, day, currency, *postings):
    created = api.post(prefix + '/journal-entry-drafts', json={
        'id': identity, 'date': day, 'description': 'Synthetic portfolio entry', 'balancingCommodityCode': currency,
        'postings': [{'id': f'{identity}-{i}', **posting} for i, posting in enumerate(postings)],
    })
    assert created.status_code == 201
    assert api.post(prefix + f'/journal-entry-drafts/{identity}/post').status_code == 200


def posting(account, side, units, currency, **fields):
    return dict(accountId=account, side=side, units=units, commodityCode=currency, **fields)


def test_portfolio_projection_and_official_selected_reader(tmp_path, monkeypatch):
    with owner_client(tmp_path) as api:
        wid = create_workspace(api)['id']
        seed_holding(api, wid)
        prefix = f'/api/v3/workspaces/{wid}'
        base = prefix + '/portfolio-reviews'
        for identity, code, allowed in [('unrelated', '1102', 'DEMO'), ('international', '1103', 'FOREIGN'),
                                         ('cash-usd', '1002', 'USD')]:
            if identity == 'international':
                for symbol, kind, scale in [('USD', 'currency', 2), ('FOREIGN', 'security', 4)]:
                    assert api.post(prefix + '/commodities', json={
                        'code': symbol, 'kind': kind, 'scale': scale, 'name': symbol,
                    }).status_code == 201
            assert api.post(prefix + '/accounts', json={
                'id': identity, 'code': code, 'name': identity, 'type': 'asset', 'allowedCommodityCodes': [allowed],
            }).status_code == 201
        post(api, prefix, 'unrelated-buy', '2026-09-04', 'CNY',
             posting('unrelated', 'debit', '1', 'DEMO', valuationRate='100', rateType='cost',
                     lotAction='acquire', lotId='unrelated-lot'),
             posting('cash', 'credit', '100', 'CNY'))
        post(api, prefix, 'foreign-buy', '2026-09-04', 'USD',
             posting('international', 'debit', '1', 'FOREIGN', valuationRate='50', rateType='cost',
                     lotAction='acquire', lotId='foreign-lot'),
             posting('cash-usd', 'credit', '50', 'USD'))
        for identity, price, stamp in [('early', '110', '2026-09-30T11:00:00+08:00'),
                                        ('later', '115', '2026-09-30T15:00:00Z'),
                                        ('beyond', '999', '2026-09-30T16:00:00Z')]:
            assert api.post(prefix + '/price-quotes', json={
                'id': identity, 'commodityCode': 'DEMO', 'quoteCommodityCode': 'CNY', 'price': price, 'asOf': stamp,
            }).status_code == 201

        def disposal(account, lot):
            return posting(account, 'credit', '1', 'DEMO', valuationRate='100', rateType='cost',
                           lotAction='dispose', lotAllocations=[{'lotId': lot, 'units': '1'}])

        post(api, prefix, 'sale', '2026-09-18', 'CNY', posting('cash', 'debit', '120', 'CNY'),
             disposal('investment', 'lot-one'), posting('gain', 'credit', '20', 'CNY'))

        def review(raw):
            auth = approval(api, base, raw, holdings=['investment', 'international'])
            return deliver(api, base, raw, auth['token']).json()['data']['id']

        receipt_id = review(candidate(wid))
        item_id = 'portfolio-review:' + receipt_id
        read_path = prefix + '/reader/portfolio-reviews/' + receipt_id
        assert item_id in {item['id'] for item in api.get(prefix + '/reader/catalog').json()['data']['items']}
        broad = bearer(grant(api, wid, 'all')['token'])
        assert item_id not in {item['id'] for item in api.get(prefix + '/reader/catalog', headers=broad).json()['data']['items']}
        assert api.get(read_path, headers=broad).status_code == 403
        selected = grant(api, wid, 'selected', [item_id])
        read = bearer(selected['token'])
        before = api.get(read_path, headers=read)
        assert before.status_code == 200 and before.headers['Cache-Control'] == 'no-store'
        evidence = before.json()['data']
        outcome = evidence['content']['outcome']
        assert {v['lotId'] for v in outcome['holdings']} == {'lot-one', 'foreign-lot'}
        assert outcome['holdings'][0]['remainingUnits'] == '1'
        currencies = {row['currency']: row for row in outcome['currencies']}
        assert currencies['CNY']['unrealizedPnL'] == '15' and currencies['CNY']['realizedPnL'] == '20'
        assert currencies['USD']['missingPriceCount'] == 1 and currencies['USD']['unrealizedPnL'] is None

        record_id = 'finance-item:' + item_id
        configured(monkeypatch, records={wid: [record_id]})
        monkeypatch.setenv('FINANCE_CORE_PLUGIN_READ_TOKEN', selected['token'])
        paths = []

        def handle(request):
            assert request.method == 'GET'
            paths.append(request.url.path)
            return api.get(request.url.path, headers={'Authorization': request.headers['authorization']})

        monkeypatch.setattr(adapter, '_client', lambda origin, token: httpx.Client(
            base_url=origin, headers=bearer(token), transport=httpx.MockTransport(handle)))
        assert adapter.connection_catalog()['readGrant']['itemIds'] == [item_id]
        assert adapter.list_scopes(wid)['scopes'][0]['records'][0]['id'] == record_id
        assert read_path not in paths
        record = adapter.read_evidence_request({
            'pluginId': 'finance-core', 'scopeId': wid, 'protocolVersion': 2, 'recordIds': [record_id],
        })['records'][0]
        assert record['revision'] == evidence['revision'] and json.loads(record['text'].split('\n', 1)[1]) == evidence
        assert paths.count(read_path) == 1
        with pytest.raises(adapter.FcUnavailable):
            adapter._portfolio_review(evidence | {'revision': '0' * 64}, wid, item_id)

        assert api.post(prefix + '/journal-entries/sale/reverse').status_code == 201
        assert api.get(read_path, headers=read).json() == before.json()
        reversed_id = review(candidate(wid, as_of=date.today().isoformat(), reconciliation='e'))
        reversed_outcome = api.get(prefix + '/reader/portfolio-reviews/' + reversed_id).json()['data']['content']['outcome']
        assert reversed_outcome['currencies'][0]['realizedPnL'] == '0'
        assert api.get(prefix + '/reader/portfolio-reviews/' + reversed_id, headers=read).status_code == 403

        post(api, prefix, 'mixed-sale', '2026-09-19', 'CNY', posting('cash', 'debit', '240', 'CNY'),
             disposal('investment', 'lot-one'), disposal('unrelated', 'unrelated-lot'), posting('gain', 'credit', '40', 'CNY'))
        mixed = api.get(read_path, headers=read).json()['data']['content']['outcome']['currencies'][0]
        assert mixed['unattributedDisposalCount'] == 1 and mixed['realizedPnL'] is None
        assert api.post('/api/v3/access-tokens/' + selected['data']['id'] + '/revoke').status_code == 200
        with pytest.raises(adapter.FcUnavailable):
            adapter.read_evidence(wid, [record_id])
