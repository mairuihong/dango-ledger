"""多账本：默认账本、数据隔离、邀请码共享与角色权限。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import auth_headers, register

MONTH = "2026-11"


def _headers(token: str, ledger_id: str | None = None) -> dict[str, str]:
    headers = auth_headers(token)
    if ledger_id:
        headers["X-Ledger-Id"] = ledger_id
    return headers


def _new_user(client: TestClient, username: str = "alice") -> tuple[str, str]:
    data = register(client, username=username, password="secret123")
    return data["token"], data["user"]["id"]


def _ledgers(client: TestClient, token: str) -> dict[str, Any]:
    response = client.get("/api/ledgers", headers=auth_headers(token))
    assert response.status_code == 200, response.text
    return response.json()


def _create_ledger(client: TestClient, token: str, name: str = "旅行账本") -> dict[str, Any]:
    response = client.post("/api/ledgers", headers=auth_headers(token), json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def _create_account(
    client: TestClient,
    token: str,
    ledger_id: str | None,
    name: str = "现金",
    initial_balance: int = 10000,
) -> dict[str, Any]:
    response = client.post(
        "/api/accounts",
        headers=_headers(token, ledger_id),
        json={"name": name, "type": "cash", "initial_balance": initial_balance},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _accounts(client: TestClient, token: str, ledger_id: str | None = None) -> list[dict[str, Any]]:
    response = client.get("/api/accounts", headers=_headers(token, ledger_id))
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_register_creates_default_ledger(client: TestClient) -> None:
    token, user_id = _new_user(client)
    result = _ledgers(client, token)
    assert result["default_id"] == user_id
    assert result["total"] == 1
    ledger = result["items"][0]
    assert ledger["id"] == user_id
    assert ledger["name"] == "我的账本"
    assert ledger["role"] == "owner"
    assert ledger["is_default"] is True
    assert ledger["members"] == 1


def test_accounts_isolated_between_ledgers(client: TestClient) -> None:
    token, default_id = _new_user(client)
    travel = _create_ledger(client, token, "旅行账本")
    _create_account(client, token, default_id, "现金", 10000)
    _create_account(client, token, travel["id"], "旅行卡", 50000)

    assert [item["name"] for item in _accounts(client, token, default_id)] == ["现金"]
    assert [item["name"] for item in _accounts(client, token, travel["id"])] == ["旅行卡"]
    # 不传账本头时落在默认账本
    assert [item["name"] for item in _accounts(client, token)] == ["现金"]


def test_transactions_and_balance_isolated(client: TestClient) -> None:
    token, default_id = _new_user(client)
    travel = _create_ledger(client, token, "旅行账本")
    _create_account(client, token, default_id, "现金", 100000)
    travel_account = _create_account(client, token, travel["id"], "旅行卡", 100000)

    response = client.post(
        "/api/transactions",
        headers=_headers(token, travel["id"]),
        json={
            "type": "expense",
            "amount": 3000,
            "account_id": travel_account["id"],
            "occurred_at": f"{MONTH}-05",
            "note": "机票",
        },
    )
    assert response.status_code == 200, response.text

    travel_list = client.get("/api/transactions", headers=_headers(token, travel["id"]))
    default_list = client.get("/api/transactions", headers=_headers(token, default_id))
    assert travel_list.json()["total"] == 1
    assert default_list.json()["total"] == 0
    assert _accounts(client, token, travel["id"])[0]["balance"] == 97000
    assert _accounts(client, token, default_id)[0]["balance"] == 100000


def test_unknown_ledger_rejected(client: TestClient) -> None:
    token, _ = _new_user(client, "alice")
    _, bob_id = _new_user(client, "bob")
    response = client.get("/api/accounts", headers=_headers(token, bob_id))
    assert response.status_code == 404
    assert response.json()["code"] == "ledger.not_found"


def test_invite_join_shares_ledger(client: TestClient) -> None:
    token, _ = _new_user(client, "alice")
    ledger = _create_ledger(client, token, "家庭账本")
    _create_account(client, token, ledger["id"], "家用卡", 20000)

    invite = client.post(f"/api/ledgers/{ledger['id']}/invites", headers=auth_headers(token))
    assert invite.status_code == 201, invite.text
    code = invite.json()["code"]

    bob_token, bob_id = _new_user(client, "bob")
    joined = client.post("/api/ledgers/join", headers=auth_headers(bob_token), json={"code": code})
    assert joined.status_code == 200, joined.text
    assert joined.json()["id"] == ledger["id"]
    assert joined.json()["role"] == "member"

    assert [item["name"] for item in _accounts(client, bob_token, ledger["id"])] == ["家用卡"]
    assert _accounts(client, bob_token) == []

    bob_ledgers = _ledgers(client, bob_token)
    assert bob_ledgers["total"] == 2
    assert bob_ledgers["items"][0]["id"] == bob_id

    reuse = client.post("/api/ledgers/join", headers=auth_headers(bob_token), json={"code": code})
    assert reuse.status_code == 409
    assert reuse.json()["code"] == "ledger.invite_used"

    members = client.get(f"/api/ledgers/{ledger['id']}/members", headers=auth_headers(token))
    assert members.status_code == 200
    assert {item["username"] for item in members.json()["items"]} == {"alice", "bob"}


def test_member_permissions_and_leave(client: TestClient) -> None:
    token, alice_id = _new_user(client, "alice")
    ledger = _create_ledger(client, token, "家庭账本")
    code = client.post(f"/api/ledgers/{ledger['id']}/invites", headers=auth_headers(token)).json()[
        "code"
    ]
    bob_token, bob_id = _new_user(client, "bob")
    assert (
        client.post(
            "/api/ledgers/join", headers=auth_headers(bob_token), json={"code": code}
        ).status_code
        == 200
    )

    rename = client.patch(
        f"/api/ledgers/{ledger['id']}", headers=auth_headers(bob_token), json={"name": "改名"}
    )
    assert rename.status_code == 403
    assert rename.json()["code"] == "ledger.forbidden"

    blocked_invite = client.post(
        f"/api/ledgers/{ledger['id']}/invites", headers=auth_headers(bob_token)
    )
    assert blocked_invite.status_code == 403

    owner_leave = client.delete(
        f"/api/ledgers/{ledger['id']}/members/{alice_id}", headers=auth_headers(token)
    )
    assert owner_leave.status_code == 409
    assert owner_leave.json()["code"] == "ledger.owner_cannot_leave"

    leave = client.delete(
        f"/api/ledgers/{ledger['id']}/members/{bob_id}", headers=auth_headers(bob_token)
    )
    assert leave.status_code == 200, leave.text
    assert client.get("/api/accounts", headers=_headers(bob_token, ledger["id"])).status_code == 404


def test_default_ledger_cannot_be_deleted(client: TestClient) -> None:
    token, default_id = _new_user(client)
    response = client.delete(f"/api/ledgers/{default_id}", headers=auth_headers(token))
    assert response.status_code == 409
    assert response.json()["code"] == "ledger.default_cannot_delete"

    extra = _create_ledger(client, token, "副账本")
    assert (
        client.delete(f"/api/ledgers/{extra['id']}", headers=auth_headers(token)).status_code == 200
    )
    remaining = _ledgers(client, token)
    assert remaining["total"] == 1
    assert remaining["items"][0]["id"] == default_id


def test_rename_ledger(client: TestClient) -> None:
    token, default_id = _new_user(client)
    response = client.patch(
        f"/api/ledgers/{default_id}", headers=auth_headers(token), json={"name": "  日常  开销 "}
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "日常 开销"


def test_ledger_limit(client: TestClient) -> None:
    token, _ = _new_user(client)
    for index in range(19):
        _create_ledger(client, token, f"账本{index}")
    over = client.post("/api/ledgers", headers=auth_headers(token), json={"name": "超出"})
    assert over.status_code == 409
    assert over.json()["code"] == "ledger.limit"


def test_budget_isolated_per_ledger(client: TestClient) -> None:
    token, default_id = _new_user(client)
    travel = _create_ledger(client, token, "旅行账本")
    for ledger_id in (default_id, travel["id"]):
        response = client.put(
            "/api/budgets",
            headers=_headers(token, ledger_id),
            json={"month": MONTH, "amount": 200000},
        )
        assert response.status_code == 200, response.text

    default_budget = client.get(
        "/api/budgets", headers=_headers(token, default_id), params={"month": MONTH}
    ).json()
    travel_budget = client.get(
        "/api/budgets", headers=_headers(token, travel["id"]), params={"month": MONTH}
    ).json()
    assert default_budget["amount"] == 200000
    assert travel_budget["amount"] == 200000

    # 旅行账本花掉 3000，默认账本的已用额度不受影响
    travel_account = _create_account(client, token, travel["id"], "旅行卡", 100000)
    client.post(
        "/api/transactions",
        headers=_headers(token, travel["id"]),
        json={
            "type": "expense",
            "amount": 3000,
            "account_id": travel_account["id"],
            "occurred_at": f"{MONTH}-06",
        },
    )
    travel_after = client.get(
        "/api/budgets", headers=_headers(token, travel["id"]), params={"month": MONTH}
    ).json()
    default_after = client.get(
        "/api/budgets", headers=_headers(token, default_id), params={"month": MONTH}
    ).json()
    assert travel_after["spent"] == 3000
    assert default_after["spent"] == 0
