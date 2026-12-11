"""End-to-end scenario checks for weigh-slip settlement.

Run against a live server:
    WORKBENCH_DB=/tmp/x.sqlite3 uvicorn app.main:app --port 8010 &
    python tests/scenario_weighing.py http://127.0.0.1:8010
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
failures: list[str] = []


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        BASE + urllib.parse.quote(path, safe="/?=&"), data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def check(name: str, condition: bool, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f"  [{detail}]" if detail and not condition else ""))
    if not condition:
        failures.append(name)


def submit(truck, trip, slip, field, weight):
    return call("POST", "/api/weighslip", {"values": {
        "车辆编号": truck, "趟次": trip, "联号": slip,
        "田块编号": field, "实称重量公斤": weight,
    }})[1]


def settle(truck, trip, fields, operator="产量员"):
    return call("POST", "/api/business/weigh-settle", {
        "车辆编号": truck, "趟次": trip, "田块": fields, "操作人": operator,
    })[1]


# 1. ledger: west settle-ready, north waiting because unconfirmed + correction
_, ledger = call("GET", "/api/business/weigh-ledger?truck=16")
groups = {g["田块编号"]: g for g in ledger["田块"]}
check("西田可结清", groups["西田"]["可结清"] is True)
check("北田等待确认", groups["北田"]["状态"] == "等待确认", groups["北田"]["状态"])
check("北田凭据含更正前后值", "240→220" in groups["北田"]["凭据"], groups["北田"]["凭据"])
check("整车不能全部收完", ledger["可全部收完"] is False)

# 2. duplicate re-submit of the west original keeps 380 and does not add actual
dupe = submit("16", "1", "0161", "西田", "380")
check("西田重投成功", dupe["ok"] is True, dupe["message"])
check("西田重投不新增", dupe["entry"]["本次是否新增"] is False)
check("西田重投实收仍 380", dupe["entry"].get("实收重量公斤") in (None, 380))

# 3. settle west only while north unconfirmed
result = settle("16", "1", [{"田块编号": "西田", "实称重量公斤": "380"}])
check("西田结清", result["结果"][0]["状态"] == "已结清", result["message"])
check("西田实收 380", result["结果"][0]["实收重量公斤"] == 380)
check("西田结清关联原联", result["结果"][0]["关联称重联"] == [1])

# duplicate re-submit after settlement must not add actual again
dupe2 = submit("16", "1", "0161", "西田", "380")
check("已结清原联重投不重复计入", dupe2["ok"] and dupe2["entry"]["本次是否新增"] is False)
_, settlement_rows = call("GET", "/api/settlement?车辆编号=16&趟次=1")
check("西田只有一张结清联", len(settlement_rows["items"]) == 1, str(settlement_rows["items"]))

# 4. north cannot settle while unconfirmed
north_wait = settle("16", "1", [{"田块编号": "北田", "实称重量公斤": "240"}])
check("北田未确认不能结清", north_wait["结果"][0]["状态"] == "等待确认")
check("北田等待给凭据", "0162" in north_wait["结果"][0]["凭据"])

# 5. correction check, then confirm turns 240 into 220
checked = call("POST", "/api/weighslip/2/actions", {"action": "核对更正"})[1]
check("核对更正给出前后值", "240" in checked["message"] and "220" in checked["message"], checked["message"])
confirmed = call("POST", "/api/weighslip/2/actions", {"action": "确认称重"})[1]
check("确认后当前重量 220", confirmed["entry"]["实称重量公斤"] == 220, str(confirmed["entry"].get("实称重量公斤")))
check("确认后保留原值 240", confirmed["entry"]["原始重量公斤"] == 240)

# 6. settle north at 220, and a wrong 240 request is rejected with evidence
north_done = settle("16", "1", [{"田块编号": "北田", "实称重量公斤": "220"}])
wrong = settle("16", "1", [{"田块编号": "北田", "实称重量公斤": "240"}])
check("北田按原值 240 结清被拒", wrong["结果"][0]["状态"] == "重量不一致", wrong["结果"][0]["状态"])
check("北田实收 220", north_done["结果"][0]["实收重量公斤"] == 220, str(north_done["结果"][0]))

# 7. harvest view separates original slip and corrected value
_, view = call("GET", "/api/business/harvest-settlement/4")
slip = next(s for s in view["原始称重联"] if s["田块编号"] == "北田")
check("收获视图原联显示原始 240", slip["原始重量公斤"] == 240)
check("收获视图原联显示当前 220", slip["当前重量公斤"] == 220)
check("收获视图实收合计 600", view["实收合计公斤"] == 600, str(view["实收合计公斤"]))
check("收获视图可收尾", view["可全部收完"] is True)

_, completion = call("GET", "/api/business/harvest-completion/4")
check("收尾核验通过", completion["可全部收完"] is True)

done = call("POST", "/api/harvest/4/actions", {"action": "确认收获"})[1]
check("收获安排凭结清联收尾", done["ok"] is True and done["entry"]["status"] == "已确认", done["message"])
_, detail = call("GET", "/api/business/weigh-slip/1")
check("西田原联实收 380", detail["称重联"]["实收重量公斤"] == 380)

# 8. same slip number in another trip does not cross fields
cross = submit("16", "2", "0161", "西田", "380")
check("同车另一趟同号联不能串西田", cross["ok"] is False, cross["message"])
cross17 = submit("17", "1", "0162", "北田", "240")
check("不同车同号联不能串北田", cross17["ok"] is False, cross17["message"])
_, ledger2 = call("GET", "/api/business/weigh-ledger?truck=16&trip=2")
check("第二趟南田仍是自己的联", ledger2["田块"][0]["田块编号"] == "南田")
check("第二趟南田未结清", ledger2["可全部收完"] is False)

print()
if failures:
    print(f"{len(failures)} check(s) failed: {failures}")
    sys.exit(1)
print("all scenario checks passed")
