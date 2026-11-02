import os

from fastapi.testclient import TestClient
import pytest

import finance_core.app_v3 as app_module


ORIGIN = 'https://synthetic.tailnet.ts.net'
SECRET = 'synthetic-only-credential-at-least-32-characters'


def private_app(tmp_path, monkeypatch):
    root = tmp_path / 'project'
    frontend = root / 'dist' / f'v{app_module.__version__}'
    frontend.mkdir(parents=True)
    (frontend / 'index.html').write_text('<main>Synthetic frontend</main>', encoding='utf-8')
    (frontend / 'private.sqlite').write_text('synthetic private file', encoding='utf-8')
    (frontend / 'secret.txt').write_text('synthetic secret file', encoding='utf-8')
    (frontend / 'assets').mkdir()
    (frontend / 'assets' / 'app.js').write_text('/* synthetic */', encoding='utf-8')
    os.link(frontend / 'secret.txt', frontend / 'assets' / 'linked.js')
    (frontend / 'branding').mkdir()
    (frontend / 'branding' / 'logo.svg').write_text('<svg/>', encoding='utf-8')
    monkeypatch.setattr(app_module, 'ROOT', root)
    return app_module.create_app(data_root=tmp_path / 'data', admin_token=SECRET, remote_origin=ORIGIN)


def test_private_access_requires_exact_origin_loopback_proxy_and_secure_cookie(tmp_path, monkeypatch):
    app = private_app(tmp_path, monkeypatch)
    with TestClient(app, base_url=ORIGIN, client=('127.0.0.1', 1234)) as api:
        page = api.get('/')
        assert page.status_code == 200
        assert 'Synthetic frontend' in page.text
        assert page.headers['cache-control'] == 'no-store'
        assert "frame-ancestors 'none'" in page.headers['content-security-policy']
        assert api.get('/private.sqlite').status_code == 404
        assert api.get('/secret.txt').status_code == 404
        assert api.get('/assets/app.js').status_code == 200
        assert api.get('/assets/linked.js').status_code == 404
        assert api.get('/branding/logo.svg').status_code == 200
        login = '/api/v3/session'
        assert api.post(login, json={'adminToken': SECRET}).status_code == 403
        assert api.post(login, headers={'Origin': 'https://evil.example'}, json={'adminToken': SECRET}).status_code == 403
        response = api.post(login, headers={'Origin': ORIGIN}, json={'adminToken': SECRET})
        assert response.status_code == 200
        cookie = response.headers['set-cookie'].lower()
        assert 'secure' in cookie and 'httponly' in cookie and 'samesite=strict' in cookie
        assert api.post('/api/v3/workspaces', headers={'Origin': 'https://evil.example'},
                        json={'displayName': 'No', 'kind': 'sandbox'}).status_code == 403
        assert api.get('/api/v3/workspaces', headers={'Host': 'evil.example'}).status_code == 403
        assert api.get('/api/v3/workspaces', headers={'Host': 'evil@synthetic.tailnet.ts.net'}).status_code == 403
        assert api.get('/api/v3/workspaces', headers={'Host': 'synthetic.tailnet.ts.net:8080'}).status_code == 403
        assert api.get('/api/v3/workspaces').status_code == 200
    with TestClient(app, base_url=ORIGIN, client=('203.0.113.10', 1234)) as api:
        assert api.get('/').status_code == 403
        assert api.post('/api/v3/session', headers={'Origin': ORIGIN}, json={'adminToken': SECRET}).status_code == 403


def test_two_synthetic_sessions_share_one_server_state(tmp_path, monkeypatch):
    app = private_app(tmp_path, monkeypatch)
    with TestClient(app, base_url=ORIGIN, client=('127.0.0.1', 1234)) as api:
        headers = {'Origin': ORIGIN}
        assert api.post('/api/v3/session', headers=headers, json={'adminToken': SECRET}).status_code == 200
        first = api.cookies.get('fc_session')
        assert api.post('/api/v3/workspaces', headers=headers, json={'displayName': 'First', 'kind': 'sandbox'}).status_code == 201
        api.cookies.clear()
        assert api.post('/api/v3/session', headers=headers, json={'adminToken': SECRET}).status_code == 200
        assert [item['displayName'] for item in api.get('/api/v3/workspaces').json()['data']] == ['First']
        assert api.post('/api/v3/workspaces', headers=headers, json={'displayName': 'Second', 'kind': 'sandbox'}).status_code == 201
        api.cookies.clear()
        api.cookies.set('fc_session', first, domain='synthetic.tailnet.ts.net', path='/api/v3')
        assert {item['displayName'] for item in api.get('/api/v3/workspaces').json()['data']} == {'First', 'Second'}


@pytest.mark.parametrize('origin', ['http://synthetic.tailnet.ts.net', 'https://example.com',
                                   'https://synthetic.tailnet.ts.net:443', 'https://synthetic.tailnet.ts.net/path',
                                   'https://synthetic.tailnet.ts.net.evil.example'])
def test_private_access_rejects_untrusted_origins(tmp_path, origin):
    with pytest.raises(ValueError, match='Tailscale'):
        app_module.create_app(data_root=tmp_path, admin_token=SECRET, remote_origin=origin)


def test_private_access_refuses_weak_credentials_and_missing_build(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, 'ROOT', tmp_path)
    with pytest.raises(ValueError, match='32 characters'):
        app_module.create_app(data_root=tmp_path / 'data', admin_token='short', remote_origin=ORIGIN)
    with pytest.raises(ValueError, match='matching frontend'):
        app_module.create_app(data_root=tmp_path / 'data', admin_token=SECRET, remote_origin=ORIGIN)
