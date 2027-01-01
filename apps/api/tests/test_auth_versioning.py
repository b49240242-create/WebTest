"""TASK-018 验收：JWT 认证、Library ACL、版本化编辑/Release 冻结与审计日志（JSON Diff）。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from tests.test_meta_workspace_api import _import_sqlite

API = "/api/v1"


def _find_wid(client: TestClient, name: str) -> str:
    body = client.get(f"{API}/workspaces?limit=200").json()
    return next(item["id"] for item in body["items"] if item["name"] == name)


def _create_user(client: TestClient, username: str, password: str = "secret123", is_admin: bool = False) -> dict:
    resp = client.post(
        f"{API}/auth/users",
        json={"username": username, "password": password, "is_admin": is_admin},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _login(client: TestClient, username: str, password: str) -> str:
    resp = client.post(f"{API}/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _first_item(client: TestClient, wid: str, item_type_sid: str, **params) -> dict:
    resp = client.get(
        f"{API}/workspaces/{wid}/items", params={"item_type_sid": item_type_sid, "limit": 5, **params}
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert items, f"no items of type {item_type_sid}"
    return items[0]


def test_auth_jwt_flow_and_guard(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    # 无令牌访问受保护接口 → 401
    resp = client.get(f"{API}/workspaces", headers={"Authorization": ""})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "not_authenticated"

    # 错误密码 → 401
    resp = client.post(f"{API}/auth/login", json={"username": "admin", "password": "wrong-pass"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "invalid_credentials"

    # 管理员登录 + /auth/me
    token = _login(client, "admin", "admin123")
    me = client.get(f"{API}/auth/me", headers=_bearer(token)).json()
    assert me["username"] == "admin" and me["is_admin"] is True

    # 伪造/篡改令牌 → 401
    bad = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    resp = client.get(f"{API}/workspaces", headers=_bearer(bad))
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "invalid_token"

    # 未带令牌调用受保护接口仍能工作（client fixture 默认头）
    assert client.get(f"{API}/workspaces/{wid}/items?limit=1").status_code == 200


def test_user_management_admin_only(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)

    # 管理员创建普通用户
    editor = _create_user(client, "editor")
    assert editor["is_admin"] is False and editor["username"] == "editor"
    # 重名 → 409
    resp = client.post(f"{API}/auth/users", json={"username": "editor", "password": "secret123"})
    assert resp.status_code == 409

    # 普通用户创建用户 → 403
    editor_token = _login(client, "editor", "secret123")
    resp = client.post(
        f"{API}/auth/users",
        json={"username": "hacker", "password": "secret123"},
        headers=_bearer(editor_token),
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "forbidden_admin"


def test_published_item_patch_409_and_new_version(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")
    item = _first_item(client, wid, "SG")
    item_id = item["id"]

    # 1) 草稿态可原地修改（初始 Released 的导入数据是冻结的吗？导入数据 status=Released →
    #    这里先验证导入的已发布对象同样受保护：PATCH 立即 409 + next_action）
    resp = client.patch(f"{API}/workspaces/{wid}/items/{item_id}", json={"name": "SHOULD-BE-BLOCKED"})
    assert resp.status_code == 409, resp.text
    err = resp.json()["error"]
    assert err["code"] == "item_frozen"
    assert err["details"]["next_action"] == "create_new_version"
    assert err["details"]["item_id"] == item_id

    # 2) 基于冻结版本创建新草稿版本 → 允许编辑
    resp = client.post(f"{API}/workspaces/{wid}/items/{item_id}/new-version", json={"reason": "修改安全目标"})
    assert resp.status_code == 201, resp.text
    new_item = resp.json()
    assert new_item["id"] != item_id
    assert new_item["version_num"] == 2 and new_item["is_latest"] is True
    assert new_item["is_frozen"] is False and new_item["status"] == "InWork"
    new_id = new_item["id"]

    # 旧版本 is_latest 被置 false，且两版本共享同一 lineage
    old_detail = client.get(f"{API}/workspaces/{wid}/items/{item_id}").json()
    assert old_detail["is_latest"] is False
    assert new_item["lineage_id"] == old_detail["lineage_id"]

    # 3) 草稿态 PATCH 成功：属性浅合并 + null 删除键
    resp = client.patch(
        f"{API}/workspaces/{wid}/items/{new_id}",
        json={"name": "Updated SG title", "attributes": {"AT_ASIL": "B", "temp_note": "to-delete"}},
    )
    assert resp.status_code == 200, resp.text
    patched = resp.json()
    assert patched["name"] == "Updated SG title"
    assert patched["attributes"]["AT_ASIL"] == "B"

    resp = client.patch(
        f"{API}/workspaces/{wid}/items/{new_id}", json={"attributes": {"temp_note": None}}
    )
    assert resp.status_code == 200
    assert "temp_note" not in resp.json()["attributes"]

    # 4) Release 发布冻结
    resp = client.post(f"{API}/workspaces/{wid}/items/{new_id}/release")
    assert resp.status_code == 200, resp.text
    released = resp.json()
    assert released["status"] == "Released" and released["is_frozen"] is True

    # 5) 已发布节点再 PATCH → 409 + next_action=create_new_version
    resp = client.patch(f"{API}/workspaces/{wid}/items/{new_id}", json={"name": "nope"})
    assert resp.status_code == 409
    err = resp.json()["error"]
    assert err["code"] == "item_frozen"
    assert err["details"]["next_action"] == "create_new_version"

    # 6) 历史：同 lineage 两个版本 + 审计日志含 JSON Diff
    history = client.get(f"{API}/workspaces/{wid}/items/{new_id}/history").json()
    assert len(history["versions"]) == 2
    version_nums = {v["version_num"] for v in history["versions"]}
    assert version_nums == {1, 2}
    actions = [log["action"] for log in history["audit_logs"]]
    assert "update_item" in actions and "release_item" in actions and "create_new_version" in actions
    update_logs = [log for log in history["audit_logs"] if log["action"] == "update_item"]
    # 两次 PATCH 各产生一条审计：改名称/AT_ASIL，以及删除临时键
    rename_log = next(log for log in update_logs if log["before_json"]["name"] != log["after_json"]["name"])
    assert rename_log["actor_username"] == "admin"
    assert rename_log["before_json"]["name"] != rename_log["after_json"]["name"]
    assert rename_log["after_json"]["attributes"]["AT_ASIL"] == "B"
    assert rename_log["before_json"]["attributes"].get("AT_ASIL") != "B"
    delete_log = next(log for log in update_logs if "temp_note" in log["before_json"]["attributes"])
    assert "temp_note" not in delete_log["after_json"]["attributes"]
    release_log = next(log for log in history["audit_logs"] if log["action"] == "release_item")
    assert release_log["before_json"]["is_frozen"] is False and release_log["after_json"]["is_frozen"] is True


def test_acl_forbidden_for_user_without_write(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    editor = _create_user(client, "editor")
    viewer = _create_user(client, "viewer")
    editor_token = _login(client, "editor", "secret123")
    viewer_token = _login(client, "viewer", "secret123")

    item = _first_item(client, wid, "SG")
    item_id = item["id"]
    detail = client.get(f"{API}/workspaces/{wid}/items/{item_id}").json()
    library_id = detail["library_id"]
    assert library_id, "demo item should belong to a library"

    # 管理员授予 editor 对 lib-safety 的 write 权限
    resp = client.put(
        f"{API}/workspaces/{wid}/libraries/{library_id}/acls",
        json={"principal_type": "user", "principal_id": editor["id"], "permission": "write"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["permission"] == "write"

    # 无 write 权限用户（viewer）PATCH → 403 Forbidden
    resp = client.patch(
        f"{API}/workspaces/{wid}/items/{item_id}",
        json={"name": "viewer-should-fail"},
        headers=_bearer(viewer_token),
    )
    assert resp.status_code == 403, resp.text
    err = resp.json()["error"]
    assert err["code"] == "forbidden"
    assert err["details"]["required"] == "write"
    assert err["details"]["granted"] is None

    # 普通用户试图给自己授权 ACL → 403
    resp = client.put(
        f"{API}/workspaces/{wid}/libraries/{library_id}/acls",
        json={"principal_type": "user", "principal_id": editor["id"], "permission": "admin"},
        headers=_bearer(editor_token),
    )
    assert resp.status_code == 403

    # 有 write 权限的 editor 在草稿态可编辑（先建新版本得到草稿）
    new_item = client.post(f"{API}/workspaces/{wid}/items/{item_id}/new-version").json()
    new_id = new_item["id"]
    resp = client.patch(
        f"{API}/workspaces/{wid}/items/{new_id}",
        json={"name": "editor-updated", "attributes": {"AT_ASIL": "C"}},
        headers=_bearer(editor_token),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "editor-updated"

    # 审计记录的操作者为 editor
    logs = client.get(f"{API}/workspaces/{wid}/audit-logs", params={"object_id": new_id}).json()
    assert logs["items"] and logs["items"][0]["actor_username"] == "editor"

    # write 权限不足以 Release（需要 release 权限）→ 403
    resp = client.post(f"{API}/workspaces/{wid}/items/{new_id}/release", headers=_bearer(editor_token))
    assert resp.status_code == 403
    assert resp.json()["error"]["details"]["required"] == "release"

    # 升级到 release 后成功
    resp = client.put(
        f"{API}/workspaces/{wid}/libraries/{library_id}/acls",
        json={"principal_type": "user", "principal_id": editor["id"], "permission": "release"},
    )
    assert resp.status_code == 200
    resp = client.post(f"{API}/workspaces/{wid}/items/{new_id}/release", headers=_bearer(editor_token))
    assert resp.status_code == 200 and resp.json()["is_frozen"] is True


def test_edge_editing_and_frozen_owner(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    meta = client.get(f"{API}/workspaces/{wid}/meta/dictionary").json()
    part_type = next(pt for pt in meta["part_types"] if pt["owner_item_type_sid"] == "SG")
    # 导入快照对象均为已发布冻结态：先创建新草稿版本作为 owner，才能在其上新建/编辑边
    source_owner = _first_item(client, wid, "SG")
    owner = client.post(f"{API}/workspaces/{wid}/items/{source_owner['id']}/new-version").json()
    assert owner["is_frozen"] is False
    target = _first_item(client, wid, part_type["def_obj_type_sid"])

    # 创建边
    resp = client.post(
        f"{API}/workspaces/{wid}/parts",
        json={
            "owner_item_id": owner["id"],
            "def_item_id": target["id"],
            "part_type_sid": part_type["sid"],
            "part_name": "manual edge",
            "attributes": {"note": "v1"},
        },
    )
    assert resp.status_code == 201, resp.text
    part = resp.json()
    part_id = part["id"]
    assert part["part_name"] == "manual edge"

    # 编辑边
    resp = client.patch(
        f"{API}/workspaces/{wid}/parts/{part_id}",
        json={"part_name": "renamed edge", "attributes": {"note": "v2"}},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["part_name"] == "renamed edge"
    assert resp.json()["attributes"]["note"] == "v2"

    logs = client.get(
        f"{API}/workspaces/{wid}/audit-logs", params={"object_type": "part", "limit": 10}
    ).json()
    update_log = next(log for log in logs["items"] if log["action"] == "update_part")
    assert update_log["before_json"]["part_name"] == "manual edge"
    assert update_log["after_json"]["part_name"] == "renamed edge"

    # Release owner 冻结后：改边 → 409 + next_action=create_new_version；删边同样 409
    resp = client.post(f"{API}/workspaces/{wid}/items/{owner['id']}/release")
    assert resp.status_code == 200, resp.text
    resp = client.patch(f"{API}/workspaces/{wid}/parts/{part_id}", json={"part_name": "blocked"})
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "item_frozen"
    assert resp.json()["error"]["details"]["next_action"] == "create_new_version"
    resp = client.delete(f"{API}/workspaces/{wid}/parts/{part_id}")
    assert resp.status_code == 409

    # 草稿 owner 上创建后可正常删除
    draft_owner = client.post(
        f"{API}/workspaces/{wid}/items/{source_owner['id']}/new-version"
    ).json()
    resp = client.post(
        f"{API}/workspaces/{wid}/parts",
        json={
            "owner_item_id": draft_owner["id"],
            "def_item_id": target["id"],
            "part_type_sid": part_type["sid"],
        },
    )
    assert resp.status_code == 201, resp.text
    tmp_part_id = resp.json()["id"]
    resp = client.delete(f"{API}/workspaces/{wid}/parts/{tmp_part_id}")
    assert resp.status_code == 204
    delete_logs = client.get(
        f"{API}/workspaces/{wid}/audit-logs", params={"object_type": "part", "limit": 20}
    ).json()
    assert any(log["action"] == "delete_part" for log in delete_logs["items"])


def test_draft_item_creation_and_permissions(migrated_client, synthetic_demo_dir):
    client, _ = migrated_client
    _import_sqlite(client, synthetic_demo_dir)
    wid = _find_wid(client, "SQLite Demo")

    # 通过任意对象详情获取一个 library_id
    sg = _first_item(client, wid, "SG")
    detail = client.get(f"{API}/workspaces/{wid}/items/{sg['id']}").json()
    library_id = detail["library_id"]

    # admin 创建草稿
    resp = client.post(
        f"{API}/workspaces/{wid}/items",
        json={
            "item_type_sid": "SG",
            "name": "Draft safety goal",
            "external_xid": "xid-sg-draft-001",
            "library_id": library_id,
            "attributes": {"AT_ASIL": "C"},
        },
    )
    assert resp.status_code == 201, resp.text
    draft = resp.json()
    assert draft["status"] == "InWork" and draft["is_frozen"] is False and draft["version_num"] == 1

    # external_xid 重复 → 409
    resp = client.post(
        f"{API}/workspaces/{wid}/items",
        json={"item_type_sid": "SG", "name": "dup", "external_xid": "xid-sg-draft-001", "library_id": library_id},
    )
    assert resp.status_code == 409

    # 普通用户（无 ACL 授权）创建带 Library 的草稿 → 403
    viewer = _create_user(client, "viewer")
    viewer_token = _login(client, "viewer", "secret123")
    resp = client.post(
        f"{API}/workspaces/{wid}/items",
        json={"item_type_sid": "SG", "name": "should fail", "library_id": library_id},
        headers=_bearer(viewer_token),
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["details"]["required"] == "write"
    assert viewer["id"]
