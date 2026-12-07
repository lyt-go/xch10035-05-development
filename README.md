# 古树名木保护管理系统

古树保护工程师、巡护技师和养护专员共同管理古树名木保护信息，记录生长监测数据，制定养护方案后按规程编制保护档案。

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
| 古树登记 | `tree_register` | 古树档案 | 古树编号、树种名称、树龄估算 |
| 生长监测 | `growth_monitor` | 监测记录 | 监测编号、古树编号、新梢长度 |
| 土壤检测 | `soil_test` | 检测记录 | 检测编号、古树编号、有机质含量 |
| 养护方案 | `conserve_plan` | 养护方案 | 方案编号、古树编号、养护类型 |
| 病虫害防治 | `pest_control` | 防治记录 | 防治编号、古树编号、害虫种类 |
| 空洞探测 | `cavity_detect` | 探测记录 | 探测编号、古树编号、探测方法 |
| 修剪记录 | `pruning_record` | 修剪记录 | 修剪编号、古树编号、修剪部位 |
| 支撑加固 | `support_install` | 加固记录 | 加固编号、古树编号、支撑类型 |
| 根系保护 | `root_protect` | 保护记录 | 记录编号、古树编号、根系裸露 |
| 树干测量 | `trunk_measure` | 测量记录 | 测量编号、古树编号、胸径CM |
| 叶片分析 | `leaf_analysis` | 分析记录 | 分析编号、古树编号、叶片含氮 |
| 灌溉记录 | `irrigation_log` | 灌溉记录 | 灌溉编号、古树编号、灌溉方式 |
| 铭牌管理 | `heritage_sign` | 铭牌档案 | 铭牌编号、古树编号、铭牌材质 |
| 光照条件 | `light_condition` | 光照记录 | 记录编号、古树编号、光照强度 |
| 风险评估 | `risk_assess` | 评估记录 | 评估编号、古树编号、倒伏风险 |
| 施肥方案 | `fertilizer_plan` | 施肥记录 | 施肥编号、古树编号、肥料类型 |
| 周边环境 | `surround_env` | 环境记录 | 记录编号、古树编号、硬化面积 |
| 繁殖培育 | `propagation` | 繁殖记录 | 繁殖编号、母树编号、繁殖方式 |
| 应急救护 | `emergency_rescue` | 救护记录 | 救护编号、古树编号、受灾类型 |
| 保护档案 | `archive_report` | 档案记录 | 档案编号、古树编号、档案类型 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 苗批分批移栽核销（繁殖培育扩展视图）

繁殖培育模块新增独立的「分批办理的移栽核销视图」：前端路由 `/transplant-writeoff`
（侧栏「移栽核销视图」，繁殖培育工作台头部也有入口），后端由
`app/services/writeoff.py` 的 `WriteoffService` 与 `app/routers/transplant_writeoff.py`
提供，接口前缀 `/api/propagation/writeoff`（兼容别名 `/api/writeoff`，OpenAPI 可查全部路径）。

核心规则与 P6 场景（上报成活 18 株 → 工地 A 选领 12 株进入装车准备但未装走 →
出圃前复点更正 10 株 → 另一已获资格工地 B 等待余量）：

- 苗批按**母树 + 成活数量**建台账；原盘点与每次复点/晚到更正只追加不覆盖，
  已生效移栽回单固化「当时取得的领苗额度 + 盘点依据」和原额度快照。
- 每次移栽回单标明**苗批、栽植地、实际领走数量**；只有已生效回单计入已出圃，
  事务内校验 `回单实领合计 + 本次 ≤ 复点成活` 与工地额度剩余，
  未出圃量不能被两个工地重复核销；同一苗批剩余苗可继续分批办理。
- 复点协调保留先到工地对更正后株数的先到现场核对资格（A：12→10，资格不丢）；
  后到工地可提交余量申请排队，仅按优先工地现场实领后的真实未出圃量分配。
- 苗批核销单（`/batches/{no}/sheet`）汇总原盘点、更正、各工地额度与回单实领；
  带「苗批编号」的保护档案在 `archive_report` 通用「提交审核」动作中也会被
  核销闸门拦截，必须核对一致；档案审核通过后调用
  `/batches/{no}/confirm-replant` 由苗圃确认哪些回单株数已作保护补植。
- 启动时自动种子 P6 冲突场景，并把 P6 苗批与 `ARCH-P6-A/B` 镜像同步到
  `propagation`、`archive_report` 通用模块表；`POST .../writeoff/reset` 可重置演练。
- 场景回归测试：`backend/tests/test_p6_writeoff.py`（15 个用例，含短装余量分流、
  晚到更正保留原出圃范围、超量/重复核销拦截、两处档案分步流程）。

