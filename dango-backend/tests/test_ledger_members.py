"""成员管理：按用户名直接加人、角色权限收紧、重复与不存在的情况。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import auth_headers, register


def _new_user(client: TestClient, username: str) -> dict[str, Any]:
    return register(client, username=username, password="secret123")


def _ledger(client: TestClient, token: str, name: str = "合住") -> str:
    created = client.post("/api/ledgers", headers=auth_headers(token), json={"name": name})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


def _add(
    client: TestClient, token: str, ledger_id: str, username: str, role: str | None = None
) -> Any:
    payload: dict[str, Any] = {"username": username}
    if role is not None:
        payload["role"] = role
    return client.post(
        f"/api/ledgers/{ledger_id}/members", headers=auth_headers(token), json=payload
    )


def test_owner_adds_member_by_username(client: TestClient) -> None:
    owner = _new_user(client, "owner")
    guest = _new_user(client, "guest")
    ledger_id = _ledger(client, owner["token"])
    account = client.post(
        "/api/accounts",
        headers={**auth_headers(owner["token"]), "X-Ledger-Id": ledger_id},
        json={"name": "家用卡", "type": "bank", "initial_balance": 100000},
    )
    assert account.status_code == 200, account.text

    added = _add(client, owner["token"], ledger_id, "guest", "viewer")
    assert added.status_code == 201, added.text
    assert added.json()["username"] == "guest"
    assert added.json()["role"] == "viewer"
    assert added.json()["user_id"] == guest["user"]["id"]

    headers = {**auth_headers(guest["token"]), "X-Ledger-Id": ledger_id}
    listed = client.get("/api/accounts", headers=headers)
    assert listed.status_code == 200, listed.text
    assert [item["name"] for item in listed.json()["items"]] == ["家用卡"]

    # viewer 只读
    denied = client.post(
        "/api/transactions",
        headers=headers,
        json={"type": "expense", "amount": 1200},
    )
    assert denied.status_code == 403
    assert denied.json()["code"] == "ledger.read_only"


def test_add_member_rejects_unknown_duplicate_and_self(client: TestClient) -> None:
    owner = _new_user(client, "owner")
    _new_user(client, "guest")
    ledger_id = _ledger(client, owner["token"])

    missing = _add(client, owner["token"], ledger_id, "nobody")
    assert missing.status_code == 404
    assert missing.json()["code"] == "ledger.user_not_found"

    assert _add(client, owner["token"], ledger_id, "guest").status_code == 201
    again = _add(client, owner["token"], ledger_id, "guest")
    assert again.status_code == 409
    assert again.json()["code"] == "ledger.member_exists"

    myself = _add(client, owner["token"], ledger_id, "owner")
    assert myself.status_code == 409
    assert myself.json()["code"] == "ledger.member_exists"


def test_member_and_admin_cannot_add_admin(client: TestClient) -> None:
    owner = _new_user(client, "owner")
    admin = _new_user(client, "admin")
    _new_user(client, "bob")
    _new_user(client, "carol")
    ledger_id = _ledger(client, owner["token"])
    assert _add(client, owner["token"], ledger_id, "admin", "admin").status_code == 201

    # admin 可以加普通成员
    ok = _add(client, admin["token"], ledger_id, "bob", "member")
    assert ok.status_code == 201, ok.text

    # admin 不能任命管理员
    denied = _add(client, admin["token"], ledger_id, "carol", "admin")
    assert denied.status_code == 403
    assert denied.json()["code"] == "ledger.forbidden"

    # member 完全不能加人
    member_denied = _add(
        client,
        client.post("/api/auth/login", json={"username": "bob", "password": "secret123"}).json()[
            "token"
        ],
        ledger_id,
        "carol",
    )
    assert member_denied.status_code == 403


def test_removed_member_can_be_added_back(client: TestClient) -> None:
    owner = _new_user(client, "owner")
    guest = _new_user(client, "guest")
    ledger_id = _ledger(client, owner["token"])
    assert _add(client, owner["token"], ledger_id, "guest").status_code == 201

    removed = client.delete(
        f"/api/ledgers/{ledger_id}/members/{guest['user']['id']}",
        headers=auth_headers(owner["token"]),
    )
    assert removed.status_code == 200, removed.text

    back = _add(client, owner["token"], ledger_id, "guest", "viewer")
    assert back.status_code == 201, back.text
    assert back.json()["role"] == "viewer"
    members = client.get(f"/api/ledgers/{ledger_id}/members", headers=auth_headers(owner["token"]))
    rows = [row for row in members.json()["items"] if row["username"] == "guest"]
    assert len(rows) == 1
    assert rows[0]["role"] == "viewer"
