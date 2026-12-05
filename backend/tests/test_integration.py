"""阶段1 集成测试 —— 直接调用 HTTP 端点"""
import json
import sys
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8000"

def req(method, path, body=None):
    data = json.dumps(body).encode() if body else None
    r = urllib.request.Request(f"{BASE}{path}", data=data, method=method)
    if data:
        r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read()) if resp.headers.get("Content-Type", "").startswith("application/json") else None
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read())
        except Exception:
            detail = {"raw": e.read().decode()}
        return e.code, detail

PASS = 0
FAIL = 0

def t(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✅ {name}")
    else:
        FAIL += 1
        print(f"  ❌ {name}")

print("=" * 60)
print("阶段1 CRUD 集成测试")
print("=" * 60)

# ---- 1. 创建 3 个项目 ----
print("\n[1] 创建多个项目")
_, p1 = req("POST", "/api/projects", {
    "name": "InnoVerify 反向质询评估系统",
    "description": "面向创新创业方案的反向质询评估平台",
    "track": "digital_economy",
    "team_name": "Inno Team",
    "team_size": 6,
    "budget_amount": 500000.00,
    "budget_currency": "CNY",
    "target_market": "高校创新创业赛事、初创团队",
    "status": "idea",
})
t("p1 创建成功，id>0", p1.get("id", 0) > 0)
t("p1 name 正确", p1["name"] == "InnoVerify 反向质询评估系统")
t("p1 track 正确", p1["track"] == "digital_economy")
t("p1 status 正确", p1["status"] == "idea")

_, p2 = req("POST", "/api/projects", {
    "name": "乡村助农直播基地",
    "track": "rural_revitalize",
    "budget_amount": 120000.50,
    "status": "seed",
})
t("p2 创建成功", p2.get("id", 0) > p1.get("id", 0))  # id 递增

_, p3 = req("POST", "/api/projects", {
    "name": "AI 医疗影像辅助诊断",
    "description": "选填 description",
    "track": "biomedical",
    "status": "series_a",
})
t("p3 创建成功", p3.get("id", 0) > p2.get("id", 0))

P1_ID = p1["id"]
P2_ID = p2["id"]
P3_ID = p3["id"]

# ---- 2. GET 列表 ----
print("\n[2] 查询列表")
_, lst = req("GET", "/api/projects")
t("list total=3", lst["total"] == 3)
t("list items=3", len(lst["items"]) == 3)
t("list 最新在前", lst["items"][0]["id"] == P3_ID)

_, lst_trk = req("GET", "/api/projects?track=biomedical")
t("filter track=biomedical total=1", lst_trk["total"] == 1 and lst_trk["items"][0]["id"] == P3_ID)

_, lst_sts = req("GET", "/api/projects?status=seed")
t("filter status=seed total=1", lst_sts["total"] == 1 and lst_sts["items"][0]["id"] == P2_ID)

_, lst_page = req("GET", "/api/projects?skip=1&limit=1")
t("分页 skip=1 limit=1", lst_page["total"] == 3 and len(lst_page["items"]) == 1)

# ---- 3. GET 单条 ----
print("\n[3] 查询单条")
_, one = req("GET", f"/api/projects/{P1_ID}")
t("查询 p1 成功", one["id"] == P1_ID and one["name"] == "InnoVerify 反向质询评估系统")

code404, _ = req("GET", "/api/projects/999999")
t("不存在项目返回 404", code404 == 404)

# ---- 4. PUT 更新 ----
print("\n[4] 更新")
_, upd = req("PUT", f"/api/projects/{P1_ID}", {
    "status": "seed",
    "team_size": 8,
})
t("更新成功", upd["status"] == "seed" and upd["team_size"] == 8)

# 再更新一个字段（部分更新）
_, upd2 = req("PUT", f"/api/projects/{P2_ID}", {"team_name": "助农合作社"})
t("部分更新成功", upd2["team_name"] == "助农合作社" and upd2["status"] == "seed")  # status 不变

code404, _ = req("PUT", "/api/projects/999999", {"status": "seed"})
t("更新不存在项目返回 404", code404 == 404)

# ---- 5. DELETE 软删除 ----
print("\n[5] 软删除")
_, del_res = req("DELETE", f"/api/projects/{P2_ID}")
t("删除成功响应", del_res == {"id": P2_ID, "deleted": True})

code404, _ = req("GET", f"/api/projects/{P2_ID}")
t("删除后 GET 返回 404", code404 == 404)

_, lst_after = req("GET", "/api/projects")
t("列表 total 减为 2", lst_after["total"] == 2)

code404, _ = req("DELETE", f"/api/projects/{P2_ID}")
t("重复删除返回 404", code404 == 404)

# ---- 6. 非法输入 ----
print("\n[6] 非法输入校验（返回 422）")
code, _ = req("POST", "/api/projects", {"description": "没有 name/track/status"})
t("缺少必填字段 → 422", code == 422)

code, _ = req("POST", "/api/projects", {
    "name": "",  # 空字符串
    "track": "digital_economy",
    "status": "idea",
})
t("空 name → 422", code == 422)

code, _ = req("POST", "/api/projects", {
    "name": "x" * 201,  # 超过 200
    "track": "digital_economy",
    "status": "idea",
})
t("name 超长 → 422", code == 422)

code, _ = req("POST", "/api/projects", {
    "name": "OK",
    "track": "not_a_track",  # 枚举外
    "status": "idea",
})
t("非法 track → 422", code == 422)

code, _ = req("POST", "/api/projects", {
    "name": "OK",
    "track": "digital_economy",
    "status": "idea",
    "team_size": 0,  # < 1
})
t("team_size 越界 → 422", code == 422)

code, _ = req("POST", "/api/projects", {
    "name": "OK",
    "track": "digital_economy",
    "status": "idea",
    "budget_amount": -100,  # < 0
})
t("budget_amount 负数 → 422", code == 422)

# ---- 7. 字段独立性检查 ----
print("\n[7] 字段独立性")
_, p1f = req("GET", f"/api/projects/{P1_ID}")
_, p3f = req("GET", f"/api/projects/{P3_ID}")
t("p1 budget_amount=500000 没被 p3 覆盖", float(p1f["budget_amount"]) == 500000.00)
t("p3 track=biomedical 保持独立", p3f["track"] == "biomedical")

# ---- 汇总 ----
print("\n" + "=" * 60)
print(f"总计：{PASS + FAIL} 项，通过：{PASS}，失败：{FAIL}")
if FAIL == 0:
    print("🎉 全部集成测试通过！")
else:
    print(f"⚠️ 有 {FAIL} 项失败")
sys.exit(0 if FAIL == 0 else 1)
