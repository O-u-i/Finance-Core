import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from finance_core.app_v3 import create_app
from test_v3 import create_workspace


@pytest.mark.parametrize('read_grant', [None, {'mode': 'living', 'itemIds': []}])
def test_remembered_tokens_are_owner_only_and_recover_after_restart(tmp_path, read_grant):
    root = tmp_path / 'data'
    admin = {'adminToken': 'synthetic-reveal-admin'}
    with TestClient(create_app(data_root=root, admin_token=admin['adminToken'])) as api:
        assert api.post('/api/v3/session', json=admin).status_code == 200
        wid = create_workspace(api)['id']
        payload = {'name': 'Synthetic token', 'workspaceIds': [wid], 'scopes': ['ledger:read']}
        legacy = api.post('/api/v3/access-tokens', json=payload).json()
        assert legacy['displayOnce'] and not (root / 'access-token-reveal.key').exists()
        created = api.post('/api/v3/access-tokens', json={**payload, 'remember': True, 'readGrant': read_grant})
        assert created.status_code == 201 and created.headers['cache-control'] == 'no-store'
        item = created.json()
        assert item['displayOnce'] is False and item['data']['canReveal'] is True
        assert item['data']['scopes'] == ['ledger:read']
        assert item['data'].get('readGrant') == read_grant

    secret, tid = item['token'], item['data']['id']
    assert secret.encode() not in (root / 'registry.sqlite3').read_bytes()
    assert secret.encode() not in (root / 'access-token-reveal.key').read_bytes()
    with TestClient(create_app(data_root=root, admin_token=admin['adminToken'])) as api:
        url = f'/api/v3/access-tokens/{tid}/reveal'
        assert api.post(url).status_code == 401
        bearer = {'Authorization': 'Bearer ' + secret}
        assert api.get('/api/v3/access-token-self', headers=bearer).json()['data'].get('readGrant') == read_grant
        assert api.post('/api/v3/session', json=admin).status_code == 200
        assert api.post(url, headers=bearer).status_code == 403
        assert api.post(url, headers={'Origin': 'https://outside.example'}).status_code == 403
        listed = api.get('/api/v3/access-tokens')
        assert item['data']['id'] in {entry['id'] for entry in listed.json()['data'] if entry.get('canReveal')}
        assert secret not in listed.text and legacy['token'] not in listed.text
        assert api.post(f"/api/v3/access-tokens/{legacy['data']['id']}/reveal").status_code == 409
        assert api.post('/api/v3/access-tokens/unknown/reveal').status_code == 404
        for _ in range(2):
            revealed = api.post(url)
            assert revealed.json() == {'token': secret} and revealed.headers['cache-control'] == 'no-store'
        assert api.post(f'/api/v3/access-tokens/{tid}/revoke').status_code == 200
        denied = api.post(url)
        assert denied.status_code == 409 and secret not in denied.text
        assert api.get('/api/v3/access-token-self', headers=bearer).status_code == 401


def test_reveal_refuses_expiry_and_invalid_key_without_breaking_existing_bearer(tmp_path):
    root = tmp_path / 'data'
    with TestClient(create_app(data_root=root, admin_token='synthetic-key-admin')) as api:
        assert api.post('/api/v3/session', json={'adminToken': 'synthetic-key-admin'}).status_code == 200
        payload = {'name': 'Synthetic token', 'workspaceIds': [create_workspace(api)['id']], 'scopes': ['ledger:read'], 'remember': True}
        expired_at = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        expired = api.post('/api/v3/access-tokens', json={**payload, 'expiresAt': expired_at}).json()
        assert api.post(f"/api/v3/access-tokens/{expired['data']['id']}/reveal").status_code == 409
        active = api.post('/api/v3/access-tokens', json=payload).json()
        key = root / 'access-token-reveal.key'
        os.link(key, root / 'synthetic-key-hardlink')
        assert api.post(f"/api/v3/access-tokens/{active['data']['id']}/reveal").status_code == 409
        refused = api.post('/api/v3/access-tokens', json=payload)
        assert refused.status_code == 422 and str(root) not in refused.text
        assert len(api.get('/api/v3/access-tokens').json()['data']) == 2
        assert api.get('/api/v3/access-token-self', headers={'Authorization': 'Bearer ' + active['token']}).status_code == 200
