"""二级分类、预设标签、常用备注的行为测试。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from tests.helpers import (
    auth_headers,
    create_account,
    create_transaction,
    find_category,
    list_categories,
    month_key,
    register,
)


def _parent(client: TestClient, token: str, name: str) -> dict:
    for category in list_categories(client, token):
        if category["name"] == name and category["parent_id"] is None:
            return category
    raise AssertionError(f"一级分类不存在: {name}")


def _children(client: TestClient, token: str, parent_id: str) -> list[dict]:
    return [item for item in list_categories(client, token) if item["parent_id"] == parent_id]


# ---------------- 二级分类种子 ----------------


def test_system_subcategories_are_seeded(client: TestClient) -> None:
    token = register(client)["token"]
    food = _parent(client, token, "餐饮")
    assert food["i18n_key"] == "food"
    assert food["is_system"] is True

    children = _children(client, token, food["id"])
    keys = {item["i18n_key"] for item in children}
    # 需求里的例子：餐饮下要有奶茶、小吃、食材
    assert {"food_milk_tea", "food_snack", "food_groceries"} <= keys
    assert all(item["kind"] == "expense" for item in children)
    assert all(item["is_system"] is True for item in children)


def test_every_subcategory_points_to_a_real_parent(client: TestClient) -> None:
    token = register(client)["token"]
    categories = list_categories(client, token)
    ids = {item["id"] for item in categories}
    for item in categories:
        if item["parent_id"] is not None:
            assert item["parent_id"] in ids, item["name"]
            parent = next(row for row in categories if row["id"] == item["parent_id"])
            assert parent["parent_id"] is None, "只允许两级分类"
            assert parent["kind"] == item["kind"]


# ---------------- 自定义二级分类 ----------------


def test_create_custom_subcategory(client: TestClient) -> None:
    token = register(client)["token"]
    food = _parent(client, token, "餐饮")
    response = client.post(
        "/api/categories",
        headers=auth_headers(token),
        json={"name": "下午茶", "kind": "expense", "parent_id": food["id"]},
    )
    assert response.status_code == 200, response.text
    created = response.json()
    assert created["parent_id"] == food["id"]
    assert created["is_system"] is False
    # 不带 parent_id 的同名分类可以并存，唯一性只在同一父下生效
    again = client.post(
        "/api/categories",
        headers=auth_headers(token),
        json={"name": "下午茶", "kind": "expense", "parent_id": food["id"]},
    )
    assert again.status_code == 409, again.text
    assert again.json()["code"] == "category.name_taken"


def test_subcategory_parent_is_validated(client: TestClient) -> None:
    token = register(client)["token"]
    food = _parent(client, token, "餐饮")

    missing = client.post(
        "/api/categories",
        headers=auth_headers(token),
        json={"name": "夜宵", "kind": "expense", "parent_id": "not-exist"},
    )
    assert missing.status_code == 404, missing.text
    assert missing.json()["code"] == "category.parent_not_found"

    mismatch = client.post(
        "/api/categories",
        headers=auth_headers(token),
        json={"name": "夜宵", "kind": "income", "parent_id": food["id"]},
    )
    assert mismatch.status_code == 400, mismatch.text
    assert mismatch.json()["code"] == "category.parent_kind_mismatch"

    child = _children(client, token, food["id"])[0]
    deep = client.post(
        "/api/categories",
        headers=auth_headers(token),
        json={"name": "夜宵", "kind": "expense", "parent_id": child["id"]},
    )
    assert deep.status_code == 400, deep.text
    assert deep.json()["code"] == "category.too_deep"


def test_delete_parent_removes_custom_children(client: TestClient) -> None:
    token = register(client)["token"]
    parent = client.post(
        "/api/categories",
        headers=auth_headers(token),
        json={"name": "宠物粮", "kind": "expense"},
    ).json()
    child = client.post(
        "/api/categories",
        headers=auth_headers(token),
        json={"name": "猫砂", "kind": "expense", "parent_id": parent["id"]},
    ).json()

    deleted = client.delete(f"/api/categories/{parent['id']}", headers=auth_headers(token))
    assert deleted.status_code == 200, deleted.text
    remaining = {item["id"] for item in list_categories(client, token)}
    assert parent["id"] not in remaining
    assert child["id"] not in remaining


# ---------------- 统计按父分类归并 ----------------


def test_stats_merge_subcategory_into_parent(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=100000)
    food = _parent(client, token, "餐饮")
    milk_tea = find_category(client, token, "奶茶")

    create_transaction(
        client, token, amount=1800, account_id=account["id"], category_id=milk_tea["id"]
    )
    create_transaction(client, token, amount=3200, account_id=account["id"], category_id=food["id"])

    response = client.get(
        "/api/stats/categories",
        headers=auth_headers(token),
        params={"month": month_key(0), "kind": "expense"},
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 1, items
    merged = items[0]
    assert merged["category_id"] == food["id"]
    assert merged["i18n_key"] == "food"
    assert merged["amount"] == 1800 + 3200
    assert merged["count"] == 2


# ---------------- 预设标签 ----------------


def test_tags_expose_presets_and_used_tags(client: TestClient) -> None:
    token = register(client)["token"]
    presets = client.get("/api/tags", headers=auth_headers(token)).json()["presets"]
    keys = {item["i18n_key"] for item in presets}
    assert {"essential", "takeout", "fixed"} <= keys
    assert presets[0]["tag"] == "刚需"

    account = create_account(client, token, initial_balance=100000)
    payload = {
        "type": "expense",
        "amount": 2500,
        "account_id": account["id"],
        "tags": ["刚需", "外卖"],
    }
    created = client.post("/api/transactions", headers=auth_headers(token), json=payload)
    assert created.status_code == 200, created.text

    data = client.get("/api/tags", headers=auth_headers(token)).json()
    used = {item["tag"] for item in data["items"]}
    assert {"刚需", "外卖"} <= used


# ---------------- 常用备注 ----------------


def test_quick_notes_accumulate_from_transactions(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=100000)

    create_transaction(client, token, note="牛肉面", account_id=account["id"])
    create_transaction(client, token, note="牛肉面", account_id=account["id"])

    data = client.get("/api/quick-notes", headers=auth_headers(token)).json()
    assert len(data["items"]) == 1
    assert data["items"][0]["text"] == "牛肉面"
    assert data["items"][0]["use_count"] == 2


def test_quick_notes_manual_create_and_delete(client: TestClient) -> None:
    token = register(client)["token"]
    created = client.post("/api/quick-notes", headers=auth_headers(token), json={"text": "早餐"})
    assert created.status_code == 200, created.text
    note_id = created.json()["id"]

    listed = client.get("/api/quick-notes", headers=auth_headers(token)).json()["items"]
    assert [item["id"] for item in listed] == [note_id]

    removed = client.delete(f"/api/quick-notes/{note_id}", headers=auth_headers(token))
    assert removed.status_code == 200, removed.text
    assert client.get("/api/quick-notes", headers=auth_headers(token)).json()["items"] == []

    again = client.delete(f"/api/quick-notes/{note_id}", headers=auth_headers(token))
    assert again.status_code == 404
    assert again.json()["code"] == "quick_note.not_found"


def test_deleted_quick_note_is_not_resurrected_by_new_transaction(
    client: TestClient,
) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=100000)
    create_transaction(client, token, note="地铁", account_id=account["id"])
    note_id = client.get("/api/quick-notes", headers=auth_headers(token)).json()["items"][0]["id"]
    client.delete(f"/api/quick-notes/{note_id}", headers=auth_headers(token))

    create_transaction(client, token, note="地铁", account_id=account["id"])
    assert client.get("/api/quick-notes", headers=auth_headers(token)).json()["items"] == []

    # 用户主动再加回来时可以复活
    revived = client.post("/api/quick-notes", headers=auth_headers(token), json={"text": "地铁"})
    assert revived.status_code == 200, revived.text
    assert revived.json()["id"] == note_id


def test_quick_notes_order_by_recent_use(client: TestClient) -> None:
    """记账页备注只有一行，顺序必须是最近用过的在前。"""

    token = register(client)["token"]
    account = create_account(client, token, initial_balance=100000)
    client.post("/api/quick-notes", headers=auth_headers(token), json={"text": "早餐"})
    # updated_at 是秒级时间戳，靠 sleep 拉开两次写入，避免顺序测试被同一秒绊倒
    time.sleep(1.05)
    create_transaction(client, token, note="晚餐", account_id=account["id"])
    time.sleep(1.05)
    create_transaction(client, token, note="早餐", account_id=account["id"])

    texts = [
        item["text"]
        for item in client.get("/api/quick-notes", headers=auth_headers(token)).json()["items"]
    ]
    assert texts[0] == "早餐"
    assert "晚餐" in texts
