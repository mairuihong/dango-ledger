"""AI 记账：配置读写、草稿生成、配额与错误映射、本地分类建议。

模型调用一律用 monkeypatch 打桩，测试里不出网。
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai.provider import _extract_json
from app.errors import AppError
from tests.helpers import (
    auth_headers,
    create_account,
    create_transaction,
    find_category,
    register,
)


def _fake(payload: dict[str, Any]) -> Any:
    async def _complete(cfg: Any, messages: list[dict[str, Any]]) -> dict[str, Any]:
        return payload

    return _complete


def _configure(client: TestClient, token: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "base_url": "https://api.example.com/v1",
        "model": "demo-vision",
        "api_key": "sk-test-1234567890",
    }
    body.update(overrides)
    response = client.put("/api/ai/settings", headers=auth_headers(token), json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_status_is_unconfigured_by_default(client: TestClient) -> None:
    user = register(client)
    data = client.get("/api/ai/status", headers=auth_headers(user["token"]))
    assert data.status_code == 200, data.text
    body = data.json()
    assert body["enabled"] is True
    assert body["configured"] is False
    assert body["source"] == "none"
    assert body["has_key"] is False
    assert body["daily_quota"] == 30
    assert body["used_today"] == 0


def test_settings_roundtrip_masks_key(client: TestClient) -> None:
    user = register(client, username="cfg")
    saved = _configure(client, user["token"], daily_quota=12)
    assert saved["configured"] is True
    assert saved["source"] == "user"
    assert saved["model"] == "demo-vision"
    assert saved["daily_quota"] == 12
    # 密钥只回掩码：能确认填过，但拿不到明文
    assert saved["api_key_masked"] == "••••7890"
    assert "sk-test-1234567890" not in str(saved)

    read = client.get("/api/ai/settings", headers=auth_headers(user["token"]))
    assert read.status_code == 200, read.text
    assert read.json()["has_custom"] is True

    # 增量保存：不传 api_key 时沿用原密钥，不会被清空
    again = client.put(
        "/api/ai/settings",
        headers=auth_headers(user["token"]),
        json={"model": "demo-vision-2"},
    )
    assert again.status_code == 200, again.text
    assert again.json()["has_key"] is True
    assert again.json()["model"] == "demo-vision-2"


def test_text_draft_maps_amount_and_category(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = register(client, username="draft")
    _configure(client, user["token"])
    food = find_category(client, user["token"], "餐饮", "expense")
    monkeypatch.setattr(
        "app.ai.provider.complete_json",
        _fake(
            {
                "items": [
                    {
                        "type": "expense",
                        "amount": "48.50",
                        "occurred_at": "2026-12-02",
                        "note": "午饭 麦当劳",
                        "category": "餐饮",
                        "account": "现金",
                        "confidence": 0.92,
                    }
                ]
            }
        ),
    )
    account = create_account(client, user["token"], name="现金")
    response = client.post(
        "/api/ai/text",
        headers=auth_headers(user["token"]),
        json={"text": "今天中午麦当劳 48.5"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 1
    item = body["items"][0]
    assert item["amount"] == 4850
    assert item["type"] == "expense"
    assert item["category_id"] == food["id"]
    assert item["account_id"] == account["id"]
    assert item["confidence"] == pytest.approx(0.92)
    assert body["used_today"] == 1
    # 草稿不落库
    listed = client.get("/api/transactions", headers=auth_headers(user["token"]))
    assert listed.json()["items"] == []


def test_draft_requires_configuration(client: TestClient) -> None:
    user = register(client, username="nokey")
    response = client.post(
        "/api/ai/text",
        headers=auth_headers(user["token"]),
        json={"text": "咖啡 18"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "ai.not_configured"


def test_disabled_blocks_draft(client: TestClient) -> None:
    user = register(client, username="off")
    _configure(client, user["token"], enabled=False)
    response = client.post(
        "/api/ai/text",
        headers=auth_headers(user["token"]),
        json={"text": "咖啡 18"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "ai.disabled"


def test_daily_quota_blocks_extra_calls(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = register(client, username="quota")
    _configure(client, user["token"], daily_quota=1)
    monkeypatch.setattr(
        "app.ai.provider.complete_json",
        _fake({"items": [{"type": "expense", "amount": "10", "note": "咖啡"}]}),
    )
    first = client.post(
        "/api/ai/text", headers=auth_headers(user["token"]), json={"text": "咖啡 10"}
    )
    assert first.status_code == 200, first.text
    assert first.json()["used_today"] == 1

    second = client.post(
        "/api/ai/text", headers=auth_headers(user["token"]), json={"text": "咖啡 10"}
    )
    assert second.status_code == 429
    assert second.json()["code"] == "ai.quota_exceeded"
    assert second.json()["params"]["limit"] == 1


def test_empty_result_is_rejected_and_not_charged(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = register(client, username="nothing")
    _configure(client, user["token"])
    monkeypatch.setattr("app.ai.provider.complete_json", _fake({"items": []}))
    response = client.post("/api/ai/text", headers=auth_headers(user["token"]), json={"text": "嗯"})
    assert response.status_code == 422
    assert response.json()["code"] == "ai.nothing_found"
    status = client.get("/api/ai/status", headers=auth_headers(user["token"])).json()
    assert status["used_today"] == 0


def test_receipt_upload_rejects_unsupported_type(client: TestClient) -> None:
    user = register(client, username="upload")
    _configure(client, user["token"])
    response = client.post(
        "/api/ai/receipt",
        headers=auth_headers(user["token"]),
        files={"file": ("note.pdf", b"%PDF-1.4", "application/pdf")},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "ai.image_unsupported"


def test_receipt_upload_returns_drafts(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    user = register(client, username="photo")
    _configure(client, user["token"])
    monkeypatch.setattr(
        "app.ai.provider.complete_json",
        _fake(
            {
                "items": [
                    {"type": "expense", "amount": "12.00", "note": "拿铁"},
                    {"type": "expense", "amount": "3.00", "note": "面包"},
                ]
            }
        ),
    )
    response = client.post(
        "/api/ai/receipt",
        headers=auth_headers(user["token"]),
        files={"file": ("bill.jpg", b"\xff\xd8\xff\xe0fake", "image/jpeg")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["count"] == 2


def test_provider_errors_pass_through(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    user = register(client, username="boom")
    _configure(client, user["token"])

    async def _fail(cfg: Any, messages: list[dict[str, Any]]) -> dict[str, Any]:
        raise AppError("ai.timeout", 504, "模型响应超时")

    monkeypatch.setattr("app.ai.provider.complete_json", _fail)
    response = client.post(
        "/api/ai/text", headers=auth_headers(user["token"]), json={"text": "咖啡 10"}
    )
    assert response.status_code == 504
    assert response.json()["code"] == "ai.timeout"


def test_connection_test_endpoint(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    user = register(client, username="ping")
    _configure(client, user["token"])
    monkeypatch.setattr("app.ai.provider.complete_json", _fake({"ok": True}))
    response = client.post("/api/ai/test", headers=auth_headers(user["token"]))
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True


def test_extract_json_strips_code_fence() -> None:
    fenced = '\n\n{"items": []}\n'
    assert _extract_json(fenced) == {"items": []}
    with pytest.raises(AppError) as excinfo:
        _extract_json("完全不是 JSON")
    assert excinfo.value.code == "ai.bad_response"


def test_suggest_category_uses_history(client: TestClient) -> None:
    user = register(client, username="history")
    account = create_account(client, user["token"])
    food = find_category(client, user["token"], "餐饮", "expense")
    create_transaction(
        client,
        user["token"],
        amount=2800,
        account_id=account["id"],
        category_id=food["id"],
        note="星巴克咖啡",
    )
    response = client.post(
        "/api/ai/suggest-category",
        headers=auth_headers(user["token"]),
        json={"note": "咖啡", "type": "expense"},
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert items and items[0]["category_id"] == food["id"]
    assert items[0]["confidence"] == 1.0
