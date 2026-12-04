from fastapi.testclient import TestClient

from finance_core import api_v3
from finance_core.app_v3 import create_app


ISSUE = "/api/v3/_launcher/ticket"
REDEEM = "/api/v3/_launcher/session"
ORIGIN = "http://127.0.0.1:5174"
LOCAL_PAGE = {"host": "127.0.0.1:5174", "origin": ORIGIN}


def test_launcher_sign_in_is_opt_in(tmp_path, monkeypatch):
    monkeypatch.delenv("FINANCE_CORE_LAUNCHER_KEY", raising=False)
    monkeypatch.delenv("FINANCE_CORE_LAUNCHER_ORIGIN", raising=False)
    with TestClient(create_app(data_root=tmp_path, admin_token="synthetic-admin")) as api:
        assert api.post(ISSUE).status_code == 404
        assert api.post(REDEEM, headers=LOCAL_PAGE, json={"ticket": "a" * 64}).status_code == 404
        assert api.post("/api/v3/session", json={"adminToken": "synthetic-admin"}).status_code == 200
        assert api.get("/api/v3/me").status_code == 200


def test_launcher_ticket_requires_local_proof_origin_and_single_use(tmp_path, monkeypatch):
    key = "b" * 64
    launcher = {"authorization": f"Bearer {key}"}
    monkeypatch.setenv("FINANCE_CORE_LAUNCHER_KEY", key)
    monkeypatch.setenv("FINANCE_CORE_LAUNCHER_ORIGIN", ORIGIN)
    clock = [0.0]
    monkeypatch.setattr(api_v3, "monotonic", lambda: clock[0])
    app = create_app(data_root=tmp_path, admin_token="synthetic-admin")

    with TestClient(app, client=("127.0.0.1", 1234)) as api:
        assert api.get("/api/v3/me", headers=launcher).status_code == 401
        assert api.post(ISSUE).status_code == 403
        assert api.post(ISSUE, headers={**launcher, "origin": ORIGIN}).status_code == 403
        response = api.post(ISSUE, headers=launcher)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        old_ticket = response.text
        ticket = api.post(ISSUE, headers=launcher).text
        assert ticket != old_ticket

        assert api.post(REDEEM, headers=LOCAL_PAGE, json={"ticket": old_ticket}).status_code == 401
        for wrong_page in (
            {"host": LOCAL_PAGE["host"]},
            {**LOCAL_PAGE, "origin": "https://example.invalid"},
            {**LOCAL_PAGE, "host": "localhost:5174"},
        ):
            assert api.post(REDEEM, headers=wrong_page, json={"ticket": ticket}).status_code == 403
        remote_app = create_app(data_root=tmp_path / "remote", admin_token="synthetic-admin")
        with TestClient(remote_app, client=("192.0.2.1", 1234)) as remote:
            assert remote.post(ISSUE, headers=launcher).status_code == 403
            assert remote.post(REDEEM, headers=LOCAL_PAGE, json={"ticket": ticket}).status_code == 403

        assert api.get("/api/v3/me").status_code == 401
        session = api.post(REDEEM, headers=LOCAL_PAGE, json={"ticket": ticket})
        assert session.status_code == 204 and not session.content
        cookie = session.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/api/v3" in cookie
        assert api.get("/api/v3/me").json()["data"]["id"] == "local-owner"
        assert api.post(REDEEM, headers=LOCAL_PAGE, json={"ticket": ticket}).status_code == 401
        assert api.delete("/api/v3/session", headers=LOCAL_PAGE).status_code == 200
        assert api.get("/api/v3/me").status_code == 401

        expired = api.post(ISSUE, headers=launcher).text
        clock[0] = 60.0
        assert api.post(REDEEM, headers=LOCAL_PAGE, json={"ticket": expired}).status_code == 401
        assert api.get("/api/v3/me").status_code == 401
        paths = api.get("/openapi.json").json()["paths"]
        assert ISSUE not in paths and REDEEM not in paths
