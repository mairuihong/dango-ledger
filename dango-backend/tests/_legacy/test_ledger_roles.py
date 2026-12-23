"""角色权限（viewer 只读 / 角色调整）与操作审计。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import auth_headers, register


def _register(client: TestClient, username: str) -> dict[str, Any]:
    return register(client, username=username, password="secret123")


def _headers(token: str, ledger_id: str | None = None) -> dict[str, str]:
    headers = auth_headers(token)
    if ledger_id:
        headers["X-Ledger-Id"] = ledger_id
    return headers


def _setup_shared_ledger(client: TestClient) -> tuple[dict[str, Any], dict[str, Any], str]:
    """owner 建账本 → 按用户名把 member 加进来，返回 (owner, member, ledger_id)。"""

    owner = _register(client, "owner")
    member = _register(client, "member")
    created = client.post(
        "/api/ledgers",
        headers=_headers(owner["token"]),
        json={"name": "家庭账", "icon": "🏠"},
    )
    assert created.status_code in (200, 201), created.text
    ledger_id = created.json()["id"]
    added = client.post(
        f"/api/ledgers/{ledger_id}/members",
        headers=_headers(owner["token"]),
        json={"username": "member", "role": "member"},
    )
    assert added.status_code == 201, added.text
    return owner, member, ledger_id


def _create_expense(
    client: TestClient, token: str, ledger_id: str, amount: int = 3200
) -> dict[str, Any]:
    account = client.post(
        "/api/accounts",
        headers=_headers(token, ledger_id),
        json={"name": "现金", "type": "cash", "initial_balance": 100000},
    )
    assert account.status_code == 200, account.text
    response = client.post(
        "/api/transactions",
        headers=_headers(token, ledger_id),
        json={"type": "expense", "amount": amount, "account_id": account.json()["id"]},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _set_role(client: TestClient, owner: dict[str, Any], ledger_id: str, user_id: str, role: str):
    return client.put(
        f"/api/ledgers/{ledger_id}/members/{user_id}",
        headers=_headers(owner["token"], ledger_id),
        json={"role": role},
    )


def test_viewer_can_read_but_not_write(client: TestClient) -> None:
    owner, member, ledger_id = _setup_shared_ledger(client)
    _create_expense(client, owner["token"], ledger_id)
    member_id = member["user"]["id"]
    changed = _set_role(client, owner, ledger_id, member_id, "viewer")
    assert changed.status_code == 200, changed.text

    # 读：账本、成员、流水都正常
    listed = client.get("/api/transactions", headers=_headers(member["token"], ledger_id))
    assert listed.status_code == 200, listed.text
    members = client.get(
        f"/api/ledgers/{ledger_id}/members", headers=_headers(member["token"], ledger_id)
    )
    assert members.status_code == 200
    roles = {row["username"]: row["role"] for row in members.json()["items"]}
    assert roles["member"] == "viewer"

    # 写：统一 403 ledger.read_only
    blocked = client.post(
        "/api/transactions",
        headers=_headers(member["token"], ledger_id),
        json={"type": "expense", "amount": 100},
    )
    assert blocked.status_code == 403, blocked.text
    payload = blocked.json()
    assert payload["code"] == "ledger.read_only"
    assert payload["params"] == {}

    # 自己的默认账本不受影响：换个账本仍是可写的 member
    own = client.post(
        "/api/transactions",
        headers=_headers(member["token"]),
        json={"type": "expense", "amount": 500},
    )
    assert own.status_code == 200, own.text


def test_member_joined_ledger_can_write_until_demoted(client: TestClient) -> None:
    owner, member, ledger_id = _setup_shared_ledger(client)
    member_id = member["user"]["id"]
    ok = client.post(
        "/api/transactions",
        headers=_headers(member["token"], ledger_id),
        json={"type": "expense", "amount": 1800},
    )
    assert ok.status_code == 200, ok.text

    assert _set_role(client, owner, ledger_id, member_id, "viewer").status_code == 200
    denied = client.post(
        "/api/transactions",
        headers=_headers(member["token"], ledger_id),
        json={"type": "expense", "amount": 1800},
    )
    assert denied.status_code == 403
    # 改回 member 后恢复可写
    assert _set_role(client, owner, ledger_id, member_id, "member").status_code == 200
    again = client.post(
        "/api/transactions",
        headers=_headers(member["token"], ledger_id),
        json={"type": "expense", "amount": 1800},
    )
    assert again.status_code == 200, again.text


def test_admin_cannot_promote_to_admin(client: TestClient) -> None:
    owner, member, ledger_id = _setup_shared_ledger(client)
    second = _register(client, "second")
    assert (
        client.post(
            f"/api/ledgers/{ledger_id}/members",
            headers=_headers(owner["token"], ledger_id),
            json={"username": "second"},
        ).status_code
        == 201
    )
    assert _set_role(client, owner, ledger_id, member["user"]["id"], "admin").status_code == 200

    # admin 不能把别人提成 admin，也不能动 owner
    denied = _set_role(client, member, ledger_id, second["user"]["id"], "admin")
    assert denied.status_code == 403, denied.text
    owner_denied = _set_role(client, member, ledger_id, owner["user"]["id"], "viewer")
    assert owner_denied.status_code in (403, 409)
    # admin 可以在 member / viewer 之间调整
    ok = _set_role(client, member, ledger_id, second["user"]["id"], "viewer")
    assert ok.status_code == 200, ok.text


def test_audit_lists_collaboration_changes(client: TestClient) -> None:
    owner, member, ledger_id = _setup_shared_ledger(client)
    member_id = member["user"]["id"]
    assert _set_role(client, owner, ledger_id, member_id, "viewer").status_code == 200

    listed = client.get(
        f"/api/ledgers/{ledger_id}/audit?limit=20", headers=_headers(owner["token"], ledger_id)
    )
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    actions = [row["action"] for row in items]
    assert "member.add" in actions
    assert "member.role" in actions
    role_row = next(row for row in items if row["action"] == "member.role")
    assert role_row["detail"] == {"from": "member", "to": "viewer"}
    assert role_row["username"] == "owner"

    # member 看不到审计
    denied = client.get(
        f"/api/ledgers/{ledger_id}/audit", headers=_headers(member["token"], ledger_id)
    )
    assert denied.status_code == 403


def test_audit_records_transaction_delete(client: TestClient) -> None:
    owner, _member, ledger_id = _setup_shared_ledger(client)
    tx = _create_expense(client, owner["token"], ledger_id, 6600)
    client.delete(f"/api/transactions/{tx['id']}", headers=_headers(owner["token"], ledger_id))

    listed = client.get(
        f"/api/ledgers/{ledger_id}/audit", headers=_headers(owner["token"], ledger_id)
    )
    row = next(item for item in listed.json()["items"] if item["action"] == "transaction.delete")
    assert row["target"] == tx["id"]
    assert row["detail"]["amount"] == 6600
