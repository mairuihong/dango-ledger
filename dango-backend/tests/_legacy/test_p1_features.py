"""P1 功能测试：标签库 / 备注置顶 / 标签搜索 / 统一回收站 / 维度统计 / 导出 xlsx / 文件导入。"""

from __future__ import annotations

import io

from fastapi.testclient import TestClient

from tests.helpers import (
    auth_headers,
    create_account,
    create_category,
    create_transaction,
    find_category,
    list_transactions,
    register,
)

BILL = "\n".join(
    [
        "交易时间,交易分类,交易对方,商品说明,收/支,金额,交易状态,交易订单号",
        "2024-04-01 12:30:00,餐饮美食,牛肉面店,牛肉面,支出,32.00,交易成功,2024040122001234567890",
        "2024-04-02 08:15:00,交通出行,地铁,地铁票,支出,8.80,交易成功,2024040222009876543210",
    ]
)


def _library(client: TestClient, token: str) -> dict:
    response = client.get("/api/tags/library", headers=auth_headers(token))
    assert response.status_code == 200, response.text
    return response.json()


def test_tag_library_seeds_presets_once(client: TestClient) -> None:
    token = register(client)["token"]
    first = _library(client, token)
    assert len(first["items"]) == 20
    assert first["items"][0]["tag"] == "刚需"
    assert first["items"][0]["i18n_key"] == "essential"
    # 再进一次不会重复灌
    second = _library(client, token)
    assert len(second["items"]) == 20


def test_tag_create_rename_and_delete_keeps_history(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    category = find_category(client, token, "餐饮", "expense")
    tx = create_transaction(
        client,
        token,
        account_id=account["id"],
        category_id=category["id"],
        amount=3200,
        note="牛肉面",
        tags=["刚需"],
    )
    assert tx["tags"] == ["刚需"]

    # 新增标签
    created = client.post("/api/tags", headers=auth_headers(token), json={"tag": "跑腿"})
    assert created.status_code == 200, created.text
    tag_id = created.json()["id"]

    # 重名冲突
    dup = client.post("/api/tags", headers=auth_headers(token), json={"tag": "跑腿"})
    assert dup.status_code == 409, dup.text
    assert dup.json()["code"] == "tag.exists"

    # 改名后历史账单上的标签跟着走
    renamed = client.patch(
        f"/api/tags/{tag_id}", headers=auth_headers(token), json={"tag": "跑腿费"}
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["tag"] == "跑腿费"

    # 删除只从候选里移除，账单上的标签还在
    deleted = client.delete(f"/api/tags/{tag_id}", headers=auth_headers(token))
    assert deleted.status_code == 200, deleted.text
    library = _library(client, token)
    assert all(item["id"] != tag_id for item in library["items"])
    kept = next(
        item for item in list_transactions(client, token)["items"] if item["id"] == tx["id"]
    )
    assert kept["tags"] == ["刚需"]


def test_tag_usage_count_in_library(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    category = find_category(client, token, "餐饮", "expense")
    create_transaction(
        client,
        token,
        account_id=account["id"],
        category_id=category["id"],
        amount=1800,
        tags=["外卖"],
    )
    library = _library(client, token)
    counts = {item["tag"]: item["count"] for item in library["items"]}
    assert counts["外卖"] == 1


def test_keyword_search_hits_tags(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    category = find_category(client, token, "餐饮", "expense")
    create_transaction(
        client,
        token,
        account_id=account["id"],
        category_id=category["id"],
        amount=2000,
        note="随便写的",
        tags=["报销"],
    )
    create_transaction(
        client,
        token,
        account_id=account["id"],
        category_id=category["id"],
        amount=1500,
        note="午饭",
    )

    found = list_transactions(client, token, keyword="报销")
    assert found["total"] == 1
    assert found["items"][0]["tags"] == ["报销"]

    # 分类名仍然能搜到
    by_category = list_transactions(client, token, keyword="餐饮")
    assert by_category["total"] == 2


def test_quick_note_pin_and_order(client: TestClient) -> None:
    token = register(client)["token"]
    first = client.post(
        "/api/quick-notes", headers=auth_headers(token), json={"text": "早饭"}
    ).json()
    assert first["text"] == "早饭"
    second = client.post(
        "/api/quick-notes", headers=auth_headers(token), json={"text": "打车"}
    ).json()

    pinned = client.patch(
        f"/api/quick-notes/{second['id']}/pin",
        headers=auth_headers(token),
        json={"pinned": True},
    )
    assert pinned.status_code == 200, pinned.text
    assert pinned.json()["pinned"] is True

    items = client.get("/api/quick-notes", headers=auth_headers(token)).json()["items"]
    assert items[0]["id"] == second["id"]

    unpinned = client.patch(
        f"/api/quick-notes/{second['id']}/pin",
        headers=auth_headers(token),
        json={"pinned": False},
    )
    assert unpinned.status_code == 200, unpinned.text
    # 取消置顶会刷新 updated_at，所以最近操作过的排在前面；同一秒内新增时用 rowid 兜底，
    # 方向与 updated_at 一致（新的在前），这条断言不依赖两次创建是否落在同一秒。
    items = client.get("/api/quick-notes", headers=auth_headers(token)).json()["items"]
    assert items[0]["id"] == second["id"]

    missing = client.patch(
        "/api/quick-notes/not-exist/pin",
        headers=auth_headers(token),
        json={"pinned": True},
    )
    assert missing.status_code == 404, missing.text


def test_trash_lists_and_restores_four_kinds(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, name="待删账户")
    category = create_category(client, token, name="待删分类")
    rule = client.post(
        "/api/recurring",
        headers=auth_headers(token),
        json={
            "name": "房租",
            "type": "expense",
            "amount": 150000,
            "account_id": account["id"],
            "frequency": "monthly",
            "day_of_month": 1,
            "start_month": "2026-01",
        },
    )
    assert rule.status_code == 200, rule.text
    rule_id = rule.json()["id"]

    tx = create_transaction(
        client,
        token,
        account_id=account["id"],
        category_id=find_category(client, token, "餐饮", "expense")["id"],
        amount=3200,
        note="账单",
    )

    assert (
        client.delete(f"/api/transactions/{tx['id']}", headers=auth_headers(token)).status_code
        == 200
    )
    assert (
        client.delete(f"/api/categories/{category['id']}", headers=auth_headers(token)).status_code
        == 200
    )
    assert (
        client.delete(f"/api/recurring/{rule_id}", headers=auth_headers(token)).status_code == 200
    )
    assert (
        client.delete(f"/api/accounts/{account['id']}", headers=auth_headers(token)).status_code
        == 200
    )

    trash = client.get("/api/trash", headers=auth_headers(token))
    assert trash.status_code == 200, trash.text
    payload = trash.json()
    assert payload["transaction"]["total"] == 1
    assert payload["account"]["total"] == 1
    assert payload["category"]["total"] == 1
    assert payload["recurring"]["total"] == 1

    only_tx = client.get("/api/trash?kind=transaction", headers=auth_headers(token)).json()
    assert only_tx["account"]["items"] == []

    bad_kind = client.get("/api/trash?kind=wat", headers=auth_headers(token))
    assert bad_kind.status_code == 400, bad_kind.text

    for kind, item_id in (
        ("account", account["id"]),
        ("category", category["id"]),
        ("recurring", rule_id),
    ):
        restored = client.post(f"/api/trash/{kind}/{item_id}/restore", headers=auth_headers(token))
        assert restored.status_code == 200, restored.text

    restored_tx = client.post(
        f"/api/trash/transaction/{tx['id']}/restore", headers=auth_headers(token)
    )
    assert restored_tx.status_code == 200, restored_tx.text
    assert restored_tx.json()["id"] == tx["id"]
    assert client.get("/api/trash", headers=auth_headers(token)).json()["transaction"]["total"] == 0


def test_trash_purge_guards_references(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, name="账户A")
    category = create_category(client, token, name="分类A")
    tx = create_transaction(
        client, token, account_id=account["id"], category_id=category["id"], amount=1000
    )

    # 分类可以带着流水删除（历史账单保留分类名），但彻底删除会被有效账单挡住
    assert (
        client.delete(f"/api/categories/{category['id']}", headers=auth_headers(token)).status_code
        == 200
    )
    blocked_category = client.delete(
        f"/api/trash/category/{category['id']}", headers=auth_headers(token)
    )
    assert blocked_category.status_code == 409, blocked_category.text
    assert blocked_category.json()["code"] == "trash.category_in_use"

    # 有流水的账户连软删都不允许，先删流水才能进回收站
    blocked_account = client.delete(f"/api/accounts/{account['id']}", headers=auth_headers(token))
    assert blocked_account.status_code == 409, blocked_account.text
    assert blocked_account.json()["code"] == "account.has_transactions"

    # 恢复分类、删掉账单后再删分类，回收站里能彻底删除
    assert (
        client.post(
            f"/api/trash/category/{category['id']}/restore", headers=auth_headers(token)
        ).status_code
        == 200
    )
    for item in list_transactions(client, token)["items"]:
        client.delete(f"/api/transactions/{item['id']}", headers=auth_headers(token))
    assert (
        client.delete(f"/api/categories/{category['id']}", headers=auth_headers(token)).status_code
        == 200
    )
    purged_category = client.delete(
        f"/api/trash/category/{category['id']}", headers=auth_headers(token)
    )
    assert purged_category.status_code == 200, purged_category.text
    assert purged_category.json()["ids"] == [category["id"]]

    # 流水彻底删除连带标签
    tx_purged = client.delete(f"/api/trash/transaction/{tx['id']}", headers=auth_headers(token))
    assert tx_purged.status_code == 200, tx_purged.text
    assert tx_purged.json()["ids"] == [tx["id"]]

    # 账户清空账单后可以软删并彻底删除
    assert (
        client.delete(f"/api/accounts/{account['id']}", headers=auth_headers(token)).status_code
        == 200
    )
    purged_account = client.delete(
        f"/api/trash/account/{account['id']}", headers=auth_headers(token)
    )
    assert purged_account.status_code == 200, purged_account.text
    assert purged_account.json()["ids"] == [account["id"]]
    assert client.get("/api/trash", headers=auth_headers(token)).json()["account"]["total"] == 0


def test_trash_restore_blocks_name_clash(client: TestClient) -> None:
    token = register(client)["token"]
    category = create_category(client, token, name="奶茶")
    assert (
        client.delete(f"/api/categories/{category['id']}", headers=auth_headers(token)).status_code
        == 200
    )

    # 回收站里躺着「奶茶」时还能新建同名分类
    again = create_category(client, token, name="奶茶")
    clash = client.post(
        f"/api/trash/category/{category['id']}/restore", headers=auth_headers(token)
    )
    assert clash.status_code == 409, clash.text
    assert clash.json()["code"] == "category.name_taken"

    # 删掉新建的那个之后就能恢复
    client.delete(f"/api/categories/{again['id']}", headers=auth_headers(token))
    restored = client.post(
        f"/api/trash/category/{category['id']}/restore", headers=auth_headers(token)
    )
    assert restored.status_code == 200, restored.text


def test_stats_dimensions_account_tag_week(client: TestClient) -> None:
    token = register(client)["token"]
    cash = create_account(client, token, name="现金", initial_balance=100000)
    bank = create_account(client, token, name="银行卡", initial_balance=100000)
    food = find_category(client, token, "餐饮", "expense")
    transport = find_category(client, token, "交通", "expense")
    create_transaction(
        client, token, account_id=cash["id"], category_id=food["id"], amount=5000, tags=["刚需"]
    )
    create_transaction(
        client, token, account_id=bank["id"], category_id=transport["id"], amount=880, tags=["通勤"]
    )
    create_transaction(client, token, account_id=None, category_id=food["id"], amount=1500)

    by_account = client.get("/api/stats/dimensions?dimension=account", headers=auth_headers(token))
    assert by_account.status_code == 200, by_account.text
    payload = by_account.json()
    keys = [item["key"] for item in payload["items"]]
    assert "unbound" in keys
    assert payload["total"] == 5000 + 880 + 1500
    labelled = [item["label"] for item in payload["items"] if item["key"] == "unbound"]
    assert labelled == [""]
    assert all(
        item["i18n_key"] == "unbound_account"
        for item in payload["items"]
        if item["key"] == "unbound"
    )

    by_tag = client.get("/api/stats/dimensions?dimension=tag", headers=auth_headers(token))
    assert by_tag.status_code == 200, by_tag.text
    tags = {item["key"]: item["amount"] for item in by_tag.json()["items"]}
    assert tags == {"刚需": 5000, "通勤": 880}

    by_weekday = client.get("/api/stats/dimensions?dimension=weekday", headers=auth_headers(token))
    assert by_weekday.status_code == 200, by_weekday.text
    assert len(by_weekday.json()["items"]) >= 1

    months = client.get(
        "/api/stats/dimensions?dimension=account&months=3", headers=auth_headers(token)
    )
    assert months.status_code == 200, months.text
    assert months.json()["range"].count("~") == 1


def test_export_xlsx_has_two_sheets(client: TestClient) -> None:
    from openpyxl import load_workbook

    token = register(client)["token"]
    account = create_account(client, token)
    category = find_category(client, token, "餐饮", "expense")
    create_transaction(
        client, token, account_id=account["id"], category_id=category["id"], amount=3200
    )

    response = client.get("/api/export?format=xlsx", headers=auth_headers(token))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")
    book = load_workbook(io.BytesIO(response.content))
    assert book.sheetnames == ["流水", "月度汇总"]
    sheet = book["流水"]
    assert [cell.value for cell in sheet[1]][:3] == ["日期", "类型", "金额"]
    assert sheet["C2"].value == -32.0
    assert sheet["C2"].number_format == "0.00"
    summary = book["月度汇总"]
    assert summary.max_row >= 2


def test_import_file_csv_and_xlsx(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.post(
        "/api/imports/file",
        headers=auth_headers(token),
        files={"file": ("bill.csv", BILL.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["filename"] == "bill.csv"
    assert payload["counts"]["rows"] == 2

    # GBK 编码的 CSV 也能读
    gbk = client.post(
        "/api/imports/file",
        headers=auth_headers(token),
        files={"file": ("bill-gbk.csv", BILL.encode("gb18030"), "text/csv")},
    )
    assert gbk.status_code == 200, gbk.text

    # Excel：转成 CSV 后再走同一套解析
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    for line in BILL.split("\n"):
        sheet.append(line.split(","))
    buffer = io.BytesIO()
    book.save(buffer)
    excel = client.post(
        "/api/imports/file",
        headers=auth_headers(token),
        files={
            "file": (
                "bill.xlsx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert excel.status_code == 200, excel.text
    assert excel.json()["counts"]["rows"] == 2

    bad = client.post(
        "/api/imports/file",
        headers=auth_headers(token),
        files={"file": ("bill.pdf", b"%PDF-1.4", "application/pdf")},
    )
    assert bad.status_code == 400, bad.text
    assert bad.json()["code"] == "import.file_type"

    empty = client.post(
        "/api/imports/file",
        headers=auth_headers(token),
        files={"file": ("empty.csv", b"", "text/csv")},
    )
    assert empty.status_code == 400, empty.text


def test_tag_library_orders_by_recent_use(client: TestClient) -> None:
    """记账页标签只有一行：用过的排最前，没用过的保持种子顺序。"""

    token = register(client)["token"]
    account = create_account(client, token)
    category = find_category(client, token, "餐饮", "expense")
    create_transaction(
        client,
        token,
        account_id=account["id"],
        category_id=category["id"],
        amount=2400,
        tags=["外卖"],
    )

    library = _library(client, token)
    assert library["items"][0]["tag"] == "外卖"
    assert library["items"][0]["count"] == 1
    assert library["items"][1]["tag"] == "刚需"
