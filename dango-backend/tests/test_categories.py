"""分类接口测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import (
    auth_headers,
    create_category,
    find_category,
    list_categories,
    register,
)


def test_category_list_contains_system_categories(client: TestClient) -> None:
    token = register(client)["token"]
    categories = list_categories(client, token)
    assert categories
    assert all(item["is_system"] is True for item in categories)
    assert {item["kind"] for item in categories} == {"expense", "income"}
    system_names = {item["name"] for item in categories}
    assert {"餐饮", "交通", "工资", "宠物", "旅行", "报销", "退款"} <= system_names
    # 系统分类都带稳定 i18n_key，供前端按语言渲染
    assert all(item["i18n_key"] for item in categories)
    keys = {item["name"]: item["i18n_key"] for item in categories}
    assert keys["餐饮"] == "food"
    assert keys["工资"] == "salary"
    assert keys["其他收入"] == "other_income"


def test_category_list_sorted_by_kind_and_sort(client: TestClient) -> None:
    token = register(client)["token"]
    categories = list_categories(client, token)
    keys = [(item["kind"], item["sort"]) for item in categories]
    assert keys == sorted(keys)


def test_create_custom_category(client: TestClient) -> None:
    token = register(client)["token"]
    created = create_category(client, token, "咖啡豆", "expense", "🧋", "#795548")
    assert created["name"] == "咖啡豆"
    assert created["kind"] == "expense"
    assert created["icon"] == "🧋"
    assert created["color"] == "#795548"
    assert created["is_system"] is False
    assert created["i18n_key"] == ""  # 自定义分类不做本地化
    assert created["sort"] > 90  # 排在该类型系统分类之后

    categories = list_categories(client, token)
    assert find_category(client, token, "咖啡豆", "expense")["id"] == created["id"]
    keys = [(item["kind"], item["sort"]) for item in categories]
    assert keys == sorted(keys)


def test_delete_custom_category_tombstone(client: TestClient, db) -> None:
    token = register(client)["token"]
    category = create_category(client, token, "临时分类")
    response = client.delete(f"/api/categories/{category['id']}", headers=auth_headers(token))
    assert response.status_code == 200
    assert all(item["id"] != category["id"] for item in list_categories(client, token))

    row = db.fetchone("SELECT deleted_at FROM categories WHERE id = ?", (category["id"],))
    assert row is not None and row["deleted_at"]


def test_system_category_cannot_be_deleted(client: TestClient) -> None:
    token = register(client)["token"]
    category = find_category(client, token, "餐饮", "expense")
    response = client.delete(f"/api/categories/{category['id']}", headers=auth_headers(token))
    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "category.system_readonly"
    assert "系统分类" in body["detail"]


def test_custom_categories_are_isolated(client: TestClient) -> None:
    alice = register(client, "alice")["token"]
    bob = register(client, "bob")["token"]
    category = create_category(client, alice, "Alice 专属")

    bob_categories = list_categories(client, bob)
    assert all(item["id"] != category["id"] for item in bob_categories)

    delete = client.delete(f"/api/categories/{category['id']}", headers=auth_headers(bob))
    assert delete.status_code == 404

    assert find_category(client, alice, "Alice 专属")["id"] == category["id"]


def test_category_kind_validation(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.post(
        "/api/categories",
        headers=auth_headers(token),
        json={"name": "错误类型", "kind": "unknown", "icon": "x", "color": "#000000"},
    )
    assert response.status_code == 422


def test_duplicate_custom_category_rejected(client: TestClient) -> None:
    token = register(client)["token"]
    create_category(client, token, "重复")
    response = client.post(
        "/api/categories",
        headers=auth_headers(token),
        json={"name": "重复", "kind": "expense", "icon": "x", "color": "#000000"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "category.name_taken"


def test_category_requires_auth(client: TestClient) -> None:
    response = client.get("/api/categories")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_update_custom_category(client: TestClient) -> None:
    token = register(client)["token"]
    created = create_category(client, token, "咖啡豆", "expense", "🧋", "#795548")
    response = client.put(
        f"/api/categories/{created['id']}",
        headers=auth_headers(token),
        json={"name": "手冲咖啡", "icon": "☕", "color": "#6D4C41"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == created["id"]
    assert body["name"] == "手冲咖啡"
    assert body["icon"] == "☕"
    assert body["color"] == "#6D4C41"
    assert body["kind"] == "expense"
    assert body["parent_id"] is None
    assert body["is_system"] is False
    assert find_category(client, token, "手冲咖啡")["id"] == created["id"]


def test_update_system_category_rejected(client: TestClient) -> None:
    token = register(client)["token"]
    category = find_category(client, token, "餐饮", "expense")
    response = client.put(
        f"/api/categories/{category['id']}",
        headers=auth_headers(token),
        json={"name": "改名"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "category.system_readonly"


def test_update_category_duplicate_and_isolation(client: TestClient) -> None:
    alice = register(client, "alice")["token"]
    bob = register(client, "bob")["token"]
    first = create_category(client, alice, "咖啡")
    create_category(client, alice, "奶茶")
    duplicate = client.put(
        f"/api/categories/{first['id']}",
        headers=auth_headers(alice),
        json={"name": "奶茶"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "category.name_taken"
    foreign = client.put(
        f"/api/categories/{first['id']}",
        headers=auth_headers(bob),
        json={"name": "偷改"},
    )
    assert foreign.status_code == 404
    kept = next(item for item in list_categories(client, alice) if item["id"] == first["id"])
    assert kept["name"] == "咖啡"


def test_update_category_partial_fields(client: TestClient) -> None:
    token = register(client)["token"]
    parent = create_category(client, token, "饮品")
    sub_response = client.post(
        "/api/categories",
        headers=auth_headers(token),
        json={
            "name": "拿铁",
            "kind": "expense",
            "icon": "☕",
            "color": "#795548",
            "parent_id": parent["id"],
        },
    )
    assert sub_response.status_code == 200, sub_response.text
    sub = sub_response.json()
    client.put(
        f"/api/categories/{sub['id']}",
        headers=auth_headers(token),
        json={"name": "生椰拿铁"},
    )
    updated = find_category(client, token, "生椰拿铁")
    assert updated["icon"] == "☕"
    assert updated["color"] == "#795548"
    assert updated["parent_id"] == parent["id"]
