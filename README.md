# 农田托管调度台

农技员编排托管田块、分配农机与作业时序，各方签收农事后按统一作业计划执行。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 田块登记 | `field` | 田块 | 田块编号、面积亩、土壤类型 |
| 农时编排 | `season` | 农时 | 农时名称、起止日期、作物类型 |
| 农机调度 | `machine` | 农机 | 农机编号、农机类型、驾驶员 |
| 作业通知 | `task` | 作业单 | 作业日期、作业类型、田块编号 |
| 耕耘记录 | `tillage` | 耕耘记录 | 作业日期、耕地深度、旋耕次数 |
| 播种记录 | `seed` | 播种记录 | 播种日期、种子品种、播种量斤 |
| 灌溉安排 | `irrigate` | 灌溉安排 | 灌溉日期、灌溉方式、水量方 |
| 施肥记录 | `fertilize` | 施肥记录 | 施肥日期、肥料种类、用量公斤 |
| 植保记录 | `pesticide` | 植保记录 | 施药日期、药剂名称、用量毫升 |
| 收获安排 | `harvest` | 收获安排 | 收获日期、预计产量、收割方式、运输车辆、运输趟次 |
| 称重联 | `weighslip` | 称重联 | 车辆编号、趟次、联号、田块编号、实称重量公斤、提交回执 |
| 实收结清联 | `settlement` | 实收结清联 | 结清单号、车辆编号、趟次、田块编号、实收重量公斤、关联联号 |
| 更正联 | `correction` | 更正联 | 登记编号、车辆编号、趟次、联号、原重量公斤、更正后重量公斤 |
| 烘干批次 | `drying` | 烘干批次 | 批次编号、进粮日期、水分率 |
| 仓储记录 | `storage` | 仓储记录 | 入库日期、仓号柜号、入库重量 |
| 品质检测 | `quality` | 品质检测 | 检测日期、样本编号、检测项目 |
| 变更签收 | `change` | 变更单 | 变更事项、影响田块、生效日期 |
| 田管进度 | `progress` | 田管进度 | 田块编号、当前阶段、完成率 |
| 农事笔记 | `note` | 农事笔记 | 记录日期、田块编号、观察内容 |
| 农技交接 | `handover` | 交接单 | 交出人员、接班农技、遗留事项 |
| 季末计划 | `seasonplan` | 季末计划 | 季度名称、耕种方案、植保方案 |
| 产量记录 | `cropyield` | 产量记录 | 田块编号、实收产量、亩产公斤 |
| 测土配方 | `soil` | 测土配方 | 采样日期、氮含量、磷含量 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
- 跨模块固定路径（`/api/business/*`）必须先于资源路由注册，否则会被
  `/api/{module}/{entry_id}` 当成记录详情截走。

## 同车分田称重结算

一张称重联的身份是 **车辆编号 + 趟次 + 联号 + 田块编号**：同车换趟再出现
同号联属于另一张联，不能拿来串田抵消。相关链路：

1. `POST /api/weighslip` 提交一张称重联。同一身份重复提交只补打回执
   （`提交回执`），新增字段 `本次是否新增=false`，不再新增实收；已结清的
   原联重投也不会重复计入。
2. `GET /api/business/weigh-ledger?truck=16[&trip=1]` 读取同车分田账本，
   逐田给出 `可结清` / `等待确认` / `已结清` / `缺少凭据` 和具体凭据。
3. `POST /api/business/weigh-settle` 批量结清，提交各田实称重量
   （`实收重量公斤` 或 `实称重量公斤`）。只有对应田块称重联已确认、
   且没有待确认联时才生成实收结清联；等待中的田块返回原因而不中断
   其他田块的结清。
4. `POST /api/weighslip/{id}/actions` 的 `核对更正` 核对更正联前后值，
   `确认称重` 把重量改成更正后的值（原始值保留在 `原始重量公斤`），
   之后按更正值结清。
5. `GET /api/business/harvest-settlement/{harvest_id}` 给收获经办看：
   哪些田块已凭结清联结束、每张结清联消费了哪些称重联、原联的原始值与
   更正值。`确认收获` 只有在整车各田都结清时才成功，否则返回缺失凭据。

`tests/scenario_weighing.py` 覆盖上述 16 号车场景，可直接对运行中的服务
执行：`python tests/scenario_weighing.py http://127.0.0.1:8000`。
