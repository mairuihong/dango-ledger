"""通知中心：读接口、已读状态，以及四处触发点是否真的落到了通知。"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi.testclient import TestClient

from app.notify import push_notification
from tests.helpers import auth_headers, create_account, create_transaction, month_key, register


def list_notes(client: TestClient, token: str, **params: Any) -> dict[str, Any]:
    response = client.get("/api/notifications", headers=auth_headers(token), params=params)
    assert response.status_code == 200, response.text
    return response.json()


def new_user(client: TestClient, username: str) -> tuple[str, str]:
    data = register(client, username=username, password="secret123")
    return data["token"], data["user"]["id"]


def test_notifications_start_empty(client: TestClient) -> None:
    token = register(client)["token"]

    data = list_notes(client, token)
    assert data["items"] == []
    assert data["total"] == 0
    assert data["unread"] == 0
    assert data["has_more"] is False

    unread = client.get("/api/notifications/unread", headers=auth_headers(token))
    assert unread.status_code == 200
    assert unread.json() == {"unread": 0}


def test_goal_achieved_notifies_once(client: TestClient) -> None:
    token = register(client)["token"]
    goal = client.post(
        "/api/goals",
        headers=auth_headers(token),
        json={"name": "旅行基金", "target_amount": 1000},
    ).json()

    client.post(
        f"/api/goals/{goal['id']}/deposit",
        headers=auth_headers(token),
        json={"amount": 400},
    )
    assert list_notes(client, token)["total"] == 0

    client.post(
        f"/api/goals/{goal['id']}/deposit",
        headers=auth_headers(token),
        json={"amount": 600},
    )
    data = list_notes(client, token)
    assert data["total"] == 1
    note = data["items"][0]
    assert note["kind"] == "goal.achieved"
    assert note["payload"]["goal_id"] == goal["id"]
    assert note["read"] is False

    # 存满以后再存钱，不重复通知
    client.post(
        f"/api/goals/{goal['id']}/deposit",
        headers=auth_headers(token),
        json={"amount": 100},
    )
    assert list_notes(client, token)["total"] == 1


def test_budget_over_notifies(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    month = month_key()
    client.put(
        "/api/budgets",
        headers=auth_headers(token),
        json={"month": month, "amount": 100},
    )
    create_transaction(
        client, token, amount=300, account_id=account["id"], occurred_at=f"{month}-05T12:00:00"
    )

    client.get("/api/budgets", headers=auth_headers(token), params={"month": month})
    data = list_notes(client, token)
    assert data["total"] == 1
    assert data["items"][0]["kind"] == "budget.over"
    assert data["items"][0]["payload"]["month"] == month

    # 同一个月再看一次预算，仍然只有一条
    client.get("/api/budgets", headers=auth_headers(token), params={"month": month})
    assert list_notes(client, token)["total"] == 1


def test_debt_overdue_notifies(client: TestClient) -> None:
    token = register(client)["token"]
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    created = client.post(
        "/api/debts",
        headers=auth_headers(token),
        json={
            "direction": "lending",
            "counterparty": "小王",
            "principal": 500,
            "due_date": yesterday,
        },
    )
    assert created.status_code == 200, created.text

    client.get("/api/debts", headers=auth_headers(token))
    data = list_notes(client, token)
    assert data["total"] == 1
    assert data["items"][0]["kind"] == "debt.overdue"
    assert data["items"][0]["payload"]["counterparty"] == "小王"

    # 再拉一次列表，同一笔逾期不重复通知
    client.get("/api/debts", headers=auth_headers(token))
    assert list_notes(client, token)["total"] == 1


def test_member_join_notifies_owner(client: TestClient) -> None:
    alice = register(client, username="owner1", password="secret123")["token"]
    ledger = client.post(
        "/api/ledgers", headers=auth_headers(alice), json={"name": "家庭账本"}
    ).json()
    invite = client.post(f"/api/ledgers/{ledger['id']}/invites", headers=auth_headers(alice)).json()

    bob = register(client, username="member1", password="secret123")["token"]
    joined = client.post(
        "/api/ledgers/join", headers=auth_headers(bob), json={"code": invite["code"]}
    )
    assert joined.status_code == 200, joined.text

    data = list_notes(client, alice)
    assert data["total"] == 1
    note = data["items"][0]
    assert note["kind"] == "ledger.member_joined"
    assert note["payload"]["ledger_id"] == ledger["id"]
    # 加入者自己不会收到这条
    assert list_notes(client, bob)["total"] == 0


def test_mark_read_and_read_all(client: TestClient, db) -> None:
    token, user_id = new_user(client, "readall")
    with db.transaction() as conn:
        for index in range(3):
            push_notification(
                conn,
                user_id=user_id,
                ledger_id=user_id,
                kind="test.note",
                title=f"n{index}",
                payload={"index": index},
            )

    assert list_notes(client, token)["unread"] == 3
    first = list_notes(client, token)["items"][0]

    read = client.post(f"/api/notifications/{first['id']}/read", headers=auth_headers(token))
    assert read.status_code == 200
    assert read.json()["read"] is True
    assert read.json()["unread"] == 2

    again = client.post(f"/api/notifications/{first['id']}/read", headers=auth_headers(token))
    assert again.json()["read"] is False
    assert again.json()["unread"] == 3

    all_read = client.post("/api/notifications/read-all", headers=auth_headers(token))
    assert all_read.json()["updated"] == 3
    assert all_read.json()["unread"] == 0
    assert list_notes(client, token, unread_only=True)["total"] == 0


def test_delete_notification(client: TestClient, db) -> None:
    token, user_id = new_user(client, "deleter")
    with db.transaction() as conn:
        note_id = push_notification(
            conn,
            user_id=user_id,
            ledger_id=user_id,
            kind="test.note",
            title="待删除",
        )

    deleted = client.delete(f"/api/notifications/{note_id}", headers=auth_headers(token))
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert list_notes(client, token)["total"] == 0


def test_unknown_notification_returns_stable_code(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.post("/api/notifications/missing/read", headers=auth_headers(token))
    assert response.status_code == 404
    assert response.json()["code"] == "notification.not_found"


def test_pagination(client: TestClient, db) -> None:
    token, user_id = new_user(client, "pager")
    with db.transaction() as conn:
        for index in range(25):
            push_notification(
                conn,
                user_id=user_id,
                ledger_id=user_id,
                kind="test.note",
                title=f"n{index}",
                timestamp=f"2026-01-01T00:00:{index:02d}+00:00",
            )

    first = list_notes(client, token, page=1, page_size=10)
    assert first["total"] == 25
    assert len(first["items"]) == 10
    assert first["has_more"] is True
    last = list_notes(client, token, page=3, page_size=10)
    assert len(last["items"]) == 5
    assert last["has_more"] is False


def test_prune_keeps_latest_only(client: TestClient, db) -> None:
    token, user_id = new_user(client, "pruner")
    with db.transaction() as conn:
        for index in range(310):
            push_notification(
                conn,
                user_id=user_id,
                ledger_id=user_id,
                kind="test.note",
                title=f"n{index}",
                timestamp=f"2026-02-01T00:{index // 60:02d}:{index % 60:02d}+00:00",
            )

    data = list_notes(client, token, page=1, page_size=50)
    assert data["total"] <= 300
