"""AA 分账：拆账、合计校验、结清、通知、随流水软删/恢复。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import auth_headers, create_account, create_transaction, register


def _headers(token: str, ledger_id: str | None = None) -> dict[str, str]:
    headers = auth_headers(token)
    if ledger_id:
        headers["X-Ledger-Id"] = ledger_id
    return headers


def _new_user(client: TestClient, username: str = "alice") -> tuple[str, str]:
    data = register(client, username=username, password="secret123")
    return data["token"], data["user"]["id"]


def _expense(
    client: TestClient, token: str, ledger_id: str | None = None, amount: int = 12000
) -> dict[str, Any]:
    account_resp = client.post(
        "/api/accounts",
        headers=_headers(token, ledger_id),
        json={"name": "现金", "type": "cash", "initial_balance": 100000},
    )
    assert account_resp.status_code == 200, account_resp.text
    account = account_resp.json()
    response = client.post(
        "/api/transactions",
        headers=_headers(token, ledger_id),
        json={
            "type": "expense",
            "amount": amount,
            "account_id": account["id"],
            "note": "火锅",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _put_splits(
    client: TestClient,
    token: str,
    transaction_id: str,
    items: list[dict[str, Any]],
    ledger_id: str | None = None,
):
    return client.put(
        f"/api/splits/transaction/{transaction_id}",
        headers=_headers(token, ledger_id),
        json={"items": items},
    )


def test_split_roundtrip(client: TestClient) -> None:
    token, _ = _new_user(client)
    tx = _expense(client, token)
    response = _put_splits(
        client,
        token,
        tx["id"],
        [
            {"participant": "我", "amount": 4000},
            {"participant": "小王", "amount": 4000},
            {"participant": "小李", "amount": 4000},
        ],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 3
    assert body["split_total"] == 12000

    detail = client.get(f"/api/splits/transaction/{tx['id']}", headers=auth_headers(token))
    assert detail.status_code == 200, detail.text
    assert detail.json()["split_total"] == 12000

    listing = client.get("/api/splits", headers=auth_headers(token))
    assert listing.status_code == 200, listing.text
    assert listing.json()["total"] == 3


def test_split_amount_mismatch(client: TestClient) -> None:
    token, _ = _new_user(client)
    tx = _expense(client, token, amount=12000)
    response = _put_splits(client, token, tx["id"], [{"participant": "我", "amount": 5000}])
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "split.amount_mismatch"
    assert body["params"]["expected"] == 12000
    assert body["params"]["actual"] == 5000


def test_split_rejects_income(client: TestClient) -> None:
    token, _ = _new_user(client)
    account = create_account(client, token, initial_balance=0)
    income = create_transaction(
        client, token, tx_type="income", amount=5000, account_id=account["id"]
    )
    response = _put_splits(client, token, income["id"], [{"participant": "我", "amount": 5000}])
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "split.tx_type_invalid"


def test_split_duplicate_participant(client: TestClient) -> None:
    token, _ = _new_user(client)
    tx = _expense(client, token, amount=1000)
    response = _put_splits(
        client,
        token,
        tx["id"],
        [{"participant": "小王", "amount": 500}, {"participant": " 小王 ", "amount": 500}],
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "split.duplicate_participant"


def test_split_settle_and_lock(client: TestClient, db) -> None:
    token, alice_id = _new_user(client)
    invite = client.post("/api/ledgers", headers=auth_headers(token), json={"name": "合租"})
    assert invite.status_code == 201, invite.text
    ledger_id = invite.json()["id"]

    bob_token, bob_id = _new_user(client, "bob")
    code_resp = client.post(
        f"/api/ledgers/{ledger_id}/invites", headers=auth_headers(token), json={}
    )
    assert code_resp.status_code == 201, code_resp.text
    joined = client.post(
        "/api/ledgers/join",
        headers=auth_headers(bob_token),
        json={"code": code_resp.json()["code"]},
    )
    assert joined.status_code == 200, joined.text

    tx = _expense(client, token, ledger_id=ledger_id, amount=6000)
    created = _put_splits(
        client,
        token,
        tx["id"],
        [
            {"participant": "alice", "member_id": alice_id, "amount": 3000},
            {"participant": "bob", "member_id": bob_id, "amount": 3000},
        ],
        ledger_id=ledger_id,
    )
    assert created.status_code == 200, created.text
    bob_split = next(item for item in created.json()["items"] if item["participant"] == "bob")

    settled = client.post(
        f"/api/splits/{bob_split['id']}/settle",
        headers=_headers(token, ledger_id),
        json={"settled": True},
    )
    assert settled.status_code == 200, settled.text
    assert settled.json()["settled"] is True

    notes = db.fetchall(
        "SELECT kind, user_id FROM notifications WHERE user_id = ? AND deleted_at IS NULL",
        (bob_id,),
    )
    assert [row["kind"] for row in notes] == ["split.settled"]

    blocked = _put_splits(
        client, token, tx["id"], [{"participant": "alice", "amount": 6000}], ledger_id=ledger_id
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "split.locked"

    summary = client.get("/api/splits/summary", headers=_headers(token, ledger_id))
    assert summary.status_code == 200, summary.text
    assert summary.json()["total_open"] == 3000

    undone = client.post(
        f"/api/splits/{bob_split['id']}/settle",
        headers=_headers(token, ledger_id),
        json={"settled": False},
    )
    assert undone.status_code == 200, undone.text
    assert undone.json()["settled"] is False


def test_split_follows_transaction_trash(client: TestClient) -> None:
    token, _ = _new_user(client)
    tx = _expense(client, token, amount=2000)
    created = _put_splits(client, token, tx["id"], [{"participant": "我", "amount": 2000}])
    assert created.status_code == 200, created.text

    removed = client.delete(f"/api/transactions/{tx['id']}", headers=auth_headers(token))
    assert removed.status_code == 200, removed.text
    assert client.get("/api/splits", headers=auth_headers(token)).json()["total"] == 0

    restored = client.post(f"/api/transactions/{tx['id']}/restore", headers=auth_headers(token))
    assert restored.status_code == 200, restored.text
    assert client.get("/api/splits", headers=auth_headers(token)).json()["total"] == 1


def test_split_blocks_amount_change(client: TestClient) -> None:
    token, _ = _new_user(client)
    tx = _expense(client, token, amount=3000)
    created = _put_splits(client, token, tx["id"], [{"participant": "我", "amount": 3000}])
    assert created.status_code == 200, created.text

    response = client.put(
        f"/api/transactions/{tx['id']}", headers=auth_headers(token), json={"amount": 4000}
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "split.amount_mismatch"


def test_split_isolated_between_ledgers(client: TestClient) -> None:
    token, _ = _new_user(client)
    tx = _expense(client, token, amount=2000)
    created = _put_splits(client, token, tx["id"], [{"participant": "我", "amount": 2000}])
    assert created.status_code == 200, created.text
    split_id = created.json()["items"][0]["id"]

    other_token, _ = _new_user(client, "bob")
    detail = client.get(f"/api/splits/transaction/{tx['id']}", headers=auth_headers(other_token))
    assert detail.status_code == 404, detail.text
    removed = client.delete(f"/api/splits/{split_id}", headers=auth_headers(other_token))
    assert removed.status_code == 404, removed.text


def test_split_delete(client: TestClient) -> None:
    token, _ = _new_user(client)
    tx = _expense(client, token, amount=2000)
    created = _put_splits(client, token, tx["id"], [{"participant": "我", "amount": 2000}])
    split_id = created.json()["items"][0]["id"]

    response = client.delete(f"/api/splits/{split_id}", headers=auth_headers(token))
    assert response.status_code == 200, response.text
    assert client.get("/api/splits", headers=auth_headers(token)).json()["total"] == 0
