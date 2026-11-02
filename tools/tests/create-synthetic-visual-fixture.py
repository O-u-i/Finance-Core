"""Create an isolated visual-review workspace with synthetic records only."""

import os
import sys
from pathlib import Path

if any(name in os.environ for name in ("FINANCE_CORE_ADMIN_TOKEN", "FINANCE_CORE_DATA_ROOT", "FC_UI_API_TARGET")):
    raise SystemExit("Use create-synthetic-visual-fixture.ps1 to clear FC environment variables first.")

from fastapi.testclient import TestClient

from finance_core.app_v3 import create_app


ROOT = Path(__file__).resolve().parents[2]
TMP = (ROOT / ".tmp").resolve()
SYNTHETIC_ADMIN = "synthetic-visual-review-only"


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Provide a new synthetic fixture directory under .tmp.")
    target = Path(sys.argv[1]).resolve()
    if TMP not in target.parents or target.exists():
        raise SystemExit("The synthetic fixture target must be new and under .tmp.")

    with TestClient(create_app(data_root=target, admin_token=SYNTHETIC_ADMIN)) as api:
        assert api.post("/api/v3/session", json={"adminToken": SYNTHETIC_ADMIN}).status_code == 200
        workspace = api.post("/api/v3/workspaces", json={"displayName": "Synthetic review", "kind": "sandbox"})
        assert workspace.status_code == 201
        prefix = "/api/v3/workspaces/" + workspace.json()["data"]["id"]
        assert api.post(prefix + "/demo/load-synthetic").status_code == 201
        assert api.put(prefix + "/finance-parties/owner", json={"id": "owner", "name": "Synthetic owner"}).status_code == 200
        for number, name in enumerate(("Synthetic wallet", "Synthetic reserve", "Synthetic long account name for layout checks"), 1):
            account_id = f"visual-account-{number}"
            account = {
                "id": account_id, "code": f"L{number:03d}", "name": name, "type": "asset", "subtype": "cash",
                "segment": "living", "balanceSource": "monthly_snapshot", "ownerPartyId": "owner",
                "allowedCommodityCodes": ["CNY"],
            }
            assert api.post(prefix + "/financial-accounts", json=account).status_code == 201
            for index in range(2):
                record = {
                    "id": f"visual-record-{number}-{index}", "subjectId": account_id,
                    "observedDate": f"2026-01-{15 + index:02d}", "currency": "CNY",
                    "amount": f"{number * 100 + index}.00", "source": "Synthetic review", "confirmed": True,
                }
                assert api.post(prefix + "/balance-records", json=record).status_code == 201
    print("Synthetic visual-review fixture created.")


if __name__ == "__main__":
    main()
