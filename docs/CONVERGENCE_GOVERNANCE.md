# ghost_VPD · 收敛治理规则与结构熵棘轮（Convergence Governance）

> 最新主干对账：`main@3c8512c995c90368a11a56e41a6592a46a26be25`（**`v0.4.0` 正式切版基线**，PR `#389` + `#391–#400` 已合入，详见第 11 节；初始审计锚点 `main@debff5c529dcfbad9fe36914a108eb2643707269`，对比基线 `281e42064e89419f1b73fb3291f36e7ea3d65fe8`）
> 自动化度量脚本：`python3 scripts/audit_entropy.py --json --check-ratchet`
> Tier-0 快速本地门禁：`python3 scripts/run_local_ci.py --fast`（已纳管 `test_module_layers.py` 与 `test_reviewed_exemptions.py`）

---

## 1. 关键路径强先后依赖（Theory of Constraints）

1. **Track 1（工作机实机破零轨 · 零引擎代码改动）**：在 `main@debff5c5` 上依次完成 `TC-QK-240`、`TC-QK-230-SPOT-NAME`、`TC-QK-243`（+ `TC-QK-244` 入口核验）各 2 次真机 `--record-replay` 并按人审流程晋级，将 `approved_regression` 从 `0/23` 推至 `3~4/23`；同轮验关 `#335/#336/#332/#333/#326/#247/#64` 并采回 2.0.4.102 支持区域/城市列表页控件结构摘要。
2. **Track 1.5（纯 JSON 资产放大轨 · 零引擎代码改动）**：强依赖 Track 1 破零并获取 2.0.4.102 页面树；仅通过纯 JSON 选择器重绑将 6 条已审已确认 K89 用例（`TC-QK-241/245/246/247/248/249`）跨园区化并真机重放，将 `approved_regression` 推至 `9~10/23`（收口 `#135`/`#111`）。
3. **Track 2（云端架构减法/偿债轨 · 严格后置于 `approved_regression ≥ 3/23`）**：拆分 3 个单一目标、严格 **`Δvpdtest_LOC ≤ 0`** 的纯偿债 PR：
   - **PR-A（拆双 SCC + 升守卫）**：下沉 `devices/*` 对 `unlock`/`dispatch` 的反向回调，将 `capability_runtime.py:457` 的 `ExperienceStore` 改为参数注入，把 `test_module_layers.py` 棘轮收紧至无环。
   - **PR-B（根治 P4 + 收口 P3）**：单源 `run_summary(run)` 合并 CLI / `report.py` / Console 四套投影与标签字典；抽出 `observe.usable()` 消除手写 `fresh` 检查；清除死代码/死配置（`cases.py:1161` `stale=[]`、`states.json` `ui_styles`、`policy.json` `explore_allows`）。
   - **PR-C（止血 P2 扩散）**：消除 `capability_runtime.py:28-30` 与 `policy.json:233` 的重复正则、`states.json:177` 的双写规则，并将登录/导航界面分类表退回 `apps/*/states.json`。

---

## 2. 结构熵棘轮基线（只降不升）

所有上限值由 `scripts/audit_entropy.py` 与 `vpd_skill/tests/test_module_layers.py` 强制执行，Track 2 每完成一项偿债须同步下调对应上限常量，严禁上调：

| 指标 | `281e420` (11-09) | `debff5c5` 棘轮上限 (12-02) | Track 2 目标值 |
| --- | ---: | ---: | ---: |
| 顶层 import SCC | 0 | **0** | **0** |
| 全图 SCC 数量 / 模块数（含函数内导入） | 1 / 12 | **≤ 2 / ≤ 11**（仅限既有 5+6 白名单） | **0 / 0**（阶段 ≤ 5） |
| 内部函数内延迟导入数 | 72 | **≤ 104** | **≤ 72** |
| 引擎 `qiankun_hm`/`motor_hm` 硬编码行 | 14 | **≤ 41** | **≤ 20** |
| 引擎 VPD 屏名硬编码行 | 1 | **≤ 10** | **≤ 2** |

---

## 3. PR 纪律与 Stop-Doing 冻结清单

- **单一目标 PR**：严禁再将“删除旧债/旧门禁”与“新增引擎特性”混入同一个 PR（防止掩盖真实引擎净增）。
- **引擎净增纪律**：纯资产/文档/治理 PR 须满足 `Δvpdtest_LOC = 0`；Track 2 偿债 PR 须满足 `Δvpdtest_LOC ≤ 0`。
- **Stop-Doing 硬冻结边界**（在 `approved_regression < 8/23` 且 Track 2 偿债未收口前默认挂起，调整须维护者显式裁定）：
  - 冻结新增第 6 个原子能力及 `policy.py` / `vpd_nav.py` / `login.py` 个案补丁；
  - 冻结 P2 混合渲染表面与高阶手势 5 单（`#54`、`#58`、`#82`、`#134`、`#142`）及 P3 外部通知（`#254`）；
  - 冻结 `#56` 生产事实总线扩建与 4 条受困用例硬闯（`TC-QK-216/219/226/227`）；
  - 冻结 `#136` 24 行新语料扩写、`#108/#109` 产品口径拉锯、Console 写操作/调度/录屏（`PR-W3`）、iOS / Android 驱动（Harmony 优先站稳后推进）与 RSI 新规则；
  - 冻结高风险实车运动（`TC-QK-103`）与 15 分钟长任务（`TC-QK-228`）。

---

## 4. 外部可证伪验收指标（Kill Criteria）

| 编号 | 指标与校验方式 | 证实阈值（按规划推进） | 证伪阈值（触发路线调整） |
| --- | --- | --- | --- |
| **KC-1** | 工作机下轮 `debff5c5` 零代码重放后 `vpdtest case readiness` | `approved_regression ≥ 3/23` 且关单 `#335/#336/#332/#333`（≥ 4 单） | 连续 2 轮 `TC-QK-240` 与 `230-SPOT-NAME` 仍因非产品缺陷的工具/门禁错误停在 `≤ 1/23` → 暂停 K89 批改，专案清查 `readrefs`/`verdict` |
| **KC-2** | 6 条已审 K89 适配边际成本（`Δengine_LOC / Δapproved_regression`） | `approved_regression ≥ 8/23` 且边际成本 `≤ 30 LOC/例`（目标 0） | `≥ 3` 条被迫改 `vpdtest/*.py`（`> 150 LOC/例`）→ 停止逐条改 JSON，先抽通用定位/页面模型 |
| **KC-3** | 未来 2–3 个云端 PR 引擎净增（`scripts/audit_entropy.py --base debff5c5`） | 累计 `ΔLOC ≤ 0`（净删 ≥ 200 行）且至少 2 个 PR 单 PR 净减 | 累计仍净增 `> +200 LOC` 或连续 2 PR 各增 `> +100 LOC` 且无新增回归 → 强制冻结 `vpdtest/*.py` |
| **KC-4** | AST 结构熵硬退坡（`scripts/audit_entropy.py --json`） | SCC 模块数 `11 → ≤ 5`（目标 0）；内部延迟导入 `104 → ≤ 72` | 2 个引擎 PR 后 SCC 仍 `≥ 11` 或内部延迟导入 `> 110` → 禁合新文件/新命令，强制先斩断两条核心环边 |
| **KC-5** | 业务特例收敛与能力层真实消费 | app 硬编码 `≤ 20`、屏名 `≤ 2`、重复正则与死配置清零；`requires_capabilities` 在回归用例中接入 `≥ 3` | 3 PR 后硬编码不降反升（`> 45` 或 `> 12`），或 `requires_capabilities` 接入仍 `0/43` 且能力层继续膨胀 → 冻结并瘦身能力层回薄封装 |

---

## 5. 2026-12-07 实测收敛进度与 KC-1 ~ KC-5 对账（锚定 `main@d7f4be4d`）

> 增量基线：由 [`debff5c5`](https://github.com/amazing-fish/ghost_VPD/commit/debff5c529dcfbad9fe36914a108eb2643707269) 推进至 [`d7f4be4d`](https://github.com/amazing-fish/ghost_VPD/commit/d7f4be4d435ba48ccbba039cca7b6d5cedbb5480) 并叠加本轮零引擎改动 PR（`Δvpdtest_LOC = 0`）。

### 结构熵棘轮实测演进

| 指标 | `281e420` (11-09) | `debff5c5` (12-02) | `d7f4be4d` + 本轮 KC-5 (12-07) | 目标 / 棘轮状态 |
| --- | ---: | ---: | ---: | --- |
| 顶层 import SCC | 0 | 0 | **0** | 达标（上限 `0`） |
| 全图 SCC 数量 / 模块数 | 1 / 12 | 2 / 11 | **0 / 0** | [PR #358](https://github.com/amazing-fish/ghost_VPD/pull/358) 清零并锁紧棘轮 |
| 内部函数内延迟导入数 | 72 | 104 | **43** | 远低于目标 `≤ 72`（棘轮已锁 `43`） |
| 引擎 `app_id` 硬编码行 | 14 | 41 | **20** | [PR #368](https://github.com/amazing-fish/ghost_VPD/pull/368) 达标（上限 `20`） |
| 引擎 VPD 屏名硬编码行 | 1 | 10 | **0** | [PR #368](https://github.com/amazing-fish/ghost_VPD/pull/368) 清零（上限 `0`） |
| 已知零读取死配置键 | 2 | 2 | **0** | [PR #361](https://github.com/amazing-fish/ghost_VPD/pull/361) 清零（上限 `0`） |
| `requires_capabilities` 接入用例 | 0 / 43 | 0 / 43 | **3 / 43** | 本轮 `TC-QK-214/230/242` 草案落盘并受 Tier-0 CI 守卫 |

### KC-1 ~ KC-5 实证对账单

- **KC-1（已证实 · 超额达标）**：`approved_regression` 已由 `0/23` 提升至 **`6/23`**（`TC-QK-240/241/243/244/249` + `TC-QK-230-SPOT-NAME`，`0` 条过期审核）；[`#336`](https://github.com/amazing-fish/ghost_VPD/issues/336) 已通过工作机真机重放验关关闭。
- **KC-2（已证实 · 全面达标 `10/23`，Track 1.5 闭环）**：在 [PR #374](https://github.com/amazing-fish/ghost_VPD/pull/374)（[`05409db2`](https://github.com/amazing-fish/ghost_VPD/commit/05409db2e4fef39fdd0568bbf251a2bba7d5182c)，`8/23`）之后，本轮零引擎改动 PR（`Δvpdtest_LOC = 0`）无损落盘工作机在 `05409db2` 上全字段回传的 `TC-QK-245`（`c3b0544b21d8`，`run-20261208-120916-6911` / `121141-4665`）与 `TC-QK-247`（`4e0e77132483`，`run-20261208-121402-5d6d` / `121544-032b`）晋级记录，主干 `approved_regression` 正式达成 **`10/23`**（`business_k89_map = 9/10` 全部已审 K89 地图用例清零、`business_vpd_core = 1/13`、`analysis_errors = 0`、`inspection_errors = 0`），关闭 [`#355`](https://github.com/amazing-fish/ghost_VPD/issues/355) 与 [`#340`](https://github.com/amazing-fish/ghost_VPD/issues/340)。
- **KC-3（净增冻结正式解除 · 保持 AST 结构熵棘轮硬约束）**：随着本轮 `approved_regression` 达到 **`10/23`（≥ `9/23`）**，前序因 `debff5c5 → d7f4be4d` 累计 `Δvpdtest_LOC = +205` 启动的 `vpd_skill/vpdtest/*.py` 净增冻结正式解除；后续针对实机暴露根因的引擎修补（如 [`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376) 重名车辆卡片选车校验、[`#377`](https://github.com/amazing-fish/ghost_VPD/issues/377) `vpd_ready` 搜索浮层与首页契约收敛）恢复按单一目标 PR 推进，同时继续由 `scripts/audit_entropy.py --check-ratchet` 与 `test_module_layers.py` 硬守卫结构熵只降不升。
- **KC-4（已证实 · 全面达标）**：全图 SCC 模块数 `11 → 0`，内部延迟导入 `104 → 43`，AST 棘轮已固化于 `scripts/audit_entropy.py` 与 `vpd_skill/tests/test_module_layers.py`。
- **KC-5（结构清零已达标 · 能力消费进入实测与裁定收口）**：`app_id` 硬编码 `41 → 20`、`screen_id` `10 → 0`、重复正则与死配置全部清零；`TC-QK-214`、`TC-QK-230`、`TC-QK-242` 已接入 `requires_capabilities: vpd_ready`（`capability_adopted_cases = 3/43`）。针对 [`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376)（重名同尾号车辆卡片消歧）与 [`#377`](https://github.com/amazing-fish/ghost_VPD/issues/377)（`vpd_ready` 搜索浮层退回首页 + `submit_enter`）的云端根因修复已先后经 [PR #379](https://github.com/amazing-fish/ghost_VPD/pull/379) 与 [PR #380](https://github.com/amazing-fish/ghost_VPD/pull/380) 合入主干；同时已按维护者裁定 **DEC-230 方案 A** 在本轮 PR 中收敛 `TC-QK-230` v6（严保 `within=qk_search_name_result_row` 同行绑定，取消反填 `PR01`，启用 `submit_enter`），关单 `#335` 与 `#108`。
- **KC-3 专项解冻例外（2026-12-07 · 维护者显式授权 [`#371`](https://github.com/amazing-fish/ghost_VPD/issues/371) `P1-blocker` · 已闭环）**：[PR #373](https://github.com/amazing-fish/ghost_VPD/pull/373)（[`c676621d`](https://github.com/amazing-fish/ghost_VPD/commit/c676621d3a7478cd422c4a0b4b85cc649c2c3996)）交付 B7/B6/B3 修复并已通过工作机 3/3 实机冒烟关单 `#371`；同轮 `#345` `version_diff` 诊断亦核验关单；现已合入 `10/23` 并进入「先云端修复与决策准备 → 再工作机合并验收」新阶段。

---

## 6. 三层解冻盘点与 Cloud-First 协同闭环（2026-12-08）

1. **第一层（已开放 · AST 棘轮常驻）**：**KC-3 引擎净增冻结已在 `10/23`（[PR #378](https://github.com/amazing-fish/ghost_VPD/pull/378)）正式解除**；单一目标引擎 bugfix 恢复放行（[PR #379](https://github.com/amazing-fish/ghost_VPD/pull/379) + [PR #380](https://github.com/amazing-fish/ghost_VPD/pull/380) 已验证落盘），同时继续以 `audit_entropy.py --check-ratchet` 永久锁死 `SCC = 0`、`deferred_imports_internal ≤ 43`、`app_id ≤ 20`、`screen_id = 0`。
2. **第二层（受控分级解冻候选 · 先云端后真机）**：
   - **`#136`（24 行 L5 基线扩面）**：可解冻为「先在云端完成 Batch 1 草案梳理与待 confirm 判据包，交由维护者决策签字后再统一下发工作机实测」。
   - **`#352`（加载态排除纯 `description` 节点）**：仅约 5–10 行低风险执行器清洁，建议随次轮云端 PR 顺手收口。
   - **`#56` / `#346` / `#347`**：仅限先在云端做 RFC / 影响面评估，在 KC-5 实测收口与 L5 第一批起量前不写重型引擎新特性。
3. **第三层（继续保持硬冻结 Stop-Doing）**：
   - 保持冻结 `P2-hybrid-gesture` 5 单（`#54`、`#58`、`#82`、`#134`、`#142`）、外部通知（`#254`）、空态产品拉锯（`#109`）及高风险实车/长时任务（`TC-QK-103`、`TC-QK-228`）。
4. **协同节奏约束**：除非现场紧急采证需要，所有代码/用例修改与决策背景说明优先在云端完成落盘并提交维护者裁定，再组织工作机一次性合并验收。

---

## 7. 2026-12-09 工作机实测验收分析、DEC-214/TC-QK-242 参数化与导航引擎加固

- **工作机最新实测结果（设备 `2SR0225303002019`，基于 `21e19647` / `237e2508` 汇报于 [`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376) 与 [`#355`](https://github.com/amazing-fish/ghost_VPD/issues/355)）**：
  - `TC-QK-230` v6（`hash=ec9d922e6fdb`）**`4/4 PASS`**（`run-20261209-102921-65ed` / `103352-7bde` / `104442-46ef` / `110153-785e`），工作机本地已晋级 `regression`，待导出 20 字段 replay 证据包回传云端落盘即正式达成 **`11/23`**；`TC-QK-247`（`4e0e77132483`）`2/2 PASS` 且此前已随 [PR #378](https://github.com/amazing-fish/ghost_VPD/pull/378) 入主干。
  - **20 轮耗时基线与瓶颈定位**：`TC-QK-230` 通过轮总耗时 **`95–109s`**，其中业务步骤占 **`79.7–85.5s`（~82%）**、清理 `11.7–12.6s`、`cap_setup` 呈双峰分布（热态 `2.2–2.6s` vs 冷启动退化 `9.8–14.6s`）、`dsp_p50` 为 `359–532ms`、`obs_n`（`2–41`）主导尾延迟、`lock_hits = 0`。
- **裁定确认与全参数化落盘（[PR #382](https://github.com/amazing-fish/ghost_VPD/pull/382) → [`66d871b3`](https://github.com/amazing-fish/ghost_VPD/commit/66d871b300f21309e0243d6f0db86a988c4388a5)）**：
  - **DEC-214 知识定标**：确认 `K-QK-014`（沿途找车位归属 `route_planning` 任务策略）与 `K-QK-006`（唤醒车辆无需额外 `--authorize`），同步更新 `TC-QK-214`（维持 `draft` 与 `test_data_none: true` 资产审计门禁）。
  - **`TC-QK-242` v7 全参数化与缺陷 5 Fail-Closed**：将园区/车位/POI/VIN（`parking_area` / `spot_title` / `spot_query` / `poi_id` / `vin_tail`）全面迁入 runtime `test_data`、`target_params` 与 `flows.json`（`restore_k89_a207_stair`），增补 POI 格式与 XPath 字符注入校验，并在 `runtime_data.py` 与 `execute.py` 对未绑定 `${var:...}` / `${...}` 断言与模板执行 fail-closed 拦截。
- **导航能力三大实机边界加固（[PR #383](https://github.com/amazing-fish/ghost_VPD/pull/383) → [`8a18df6c`](https://github.com/amazing-fish/ghost_VPD/commit/8a18df6ca72048ed94b870f507183044e403296e)）**：
  - **[`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376)（缺陷 3）**：在点选车辆前增加 `touch_target` 可点击接收容器与卡片单 VIN 校验，拒绝外层 `List`/`ListItem` 覆盖邻近车架号导致误触（0 次点击直接 `ambiguous`）；当全列表存在同名同型号多车（如两辆「问界 F3」）时，切车回读 `car_tab` 后自动重开车辆列表核对顶部卡片 VIN 一致性，并轮询确认退回 `car_tab` 后再放行。
  - **[`#344`](https://github.com/amazing-fish/ghost_VPD/issues/344)（缺陷 1/2）**：在 `states.json` `qk_vpd_home` 增补 `扫码充电`/`即插即充`/`加载中` 禁用约束，并在 `_check_vpd` 要求 `park_name=None` 须连续 2 帧确认（中间出现充电卡或加载标记即清零计数），阻断 ADS 冷启动充电退化卡瞬态误判。
  - **[`#352`](https://github.com/amazing-fish/ghost_VPD/issues/352)（已自动 CLOSED）**：引入同时检查 visible `text` 与 `description` 的 `_has_loading_marker(tree)`，闭环纯 `description` 加载控件误触退化误判。
- **`11/23` 主干落盘与 KC-5 实测能力消费闭环（零引擎改动 `Δvpdtest_LOC = 0`）**：
  - 无损接收工作机回传于 [`#355`](https://github.com/amazing-fish/ghost_VPD/issues/355) 的 `TC-QK-230` v6（`hash=ec9d922e6fdb` / `deps=3ab164dab305`）4 轮完整 20 字段真机 `replay` 记录（`run-20261209-102921-65ed` / `103352-7bde` / `104442-46ef` / `110153-785e`，`K-QK-TC-059 confirmed`，`0 alerts`），按 `case promote` 晋级至 `regression`。
  - 主干 `approved_regression` 达成 **`11/23`**（`business_k89_map = 9/10`、`business_vpd_core = 2/13`、`framework_smoke = 2/10`，总 `regression = 13`）；`TC-QK-230` 成为首条搭载 `requires_capabilities: vpd_ready` 晋级 `regression` 的生产业务用例，正式验证 KC-5 真机消费闭环。同步校准 `test_k89_case_display_evidence.py` 与 `test_p0_role_accounting.py` 两条全量测试陈旧基线，恢复全量 `pytest` 零失败。

---

## 8. 2026-12-09 Wave 0 云端闭环：息屏保活（>10min）、四态截图依据、回归/探索双态报告与 v0.4 范围定标

按维护者确认的 **方案 A（`report.md` + 单文件离线 `report.html` 双产出；v0.4 主打乾崑 APP 闭环，`motor_hm` 保持 `TC-MOTOR-HM-002` 基础冒烟，`#247/#332/#333` 智行登录转入 v0.5）** 及新增 **测试开始自动保持熄屏时间 >10min** 要求，Wave 0 云端工程已全量合入主干（AST 结构熵棘轮持续全绿：`SCC = 0`、`deferred_imports_internal = 43`、`app_id_literal_lines = 20`、`screen_id_literal_lines = 0`、`dead_config_keys = 0`）：

1. **[PR #385](https://github.com/amazing-fish/ghost_VPD/pull/385)（[`c87bc749`](https://github.com/amazing-fish/ghost_VPD/commit/c87bc749b065d24053be6021cc1e3f00941687bb)）**：交付 `keep_awake.py`（`run` 在 preflight+解锁通过后默认自动设置熄屏覆盖 `15 min = 900000 ms > 10min`，支持 `--keep-awake` / `--restore-keep-awake` 并防锁屏 `10000ms` 误回写）、`evidence.py`（单源四态 `verdict_evidence` 截图依据 + 轻量 `metrics` 埋点；修复 `preflight-blocked` 丢观测、清理回桌面冲掉终态图及最新 `observation.json` 损坏回退）、`report_html.py`（零 CDN 单文件离线 HTML 含内联截图与本地留存红线）及 `RunDiagnostic` 异常兜底报告。
2. **[PR #386](https://github.com/amazing-fish/ghost_VPD/pull/386)（[`d44443d2`](https://github.com/amazing-fish/ghost_VPD/commit/d44443d22fe432ed6fd93ab1a4d63162f318f1cc)）**：补齐 `suite` 汇总双态报告（`suite_summary.json` + `report.md` + `report.html`，含 `action_required` 暂停 `not_run` 与逐例结论截图）、`explore` 息屏保活 / `preflight_blocked` 截图取证 / 四态结论映射，以及 `session` 交互探索双态报告（`truncated_tail` 严守只读）。
3. **交接至工作机收口与 Wave 1**：待工作机当前执行完成后合并验关 `#376/#344/#377`、`TC-QK-242` v7（收口 `#135`）并抽验真机双态图文报告与 >10min 息屏保活；随后进入 **Wave 1（`B1` 10 行非控车扩面，覆盖 `10/150 → 20/150`，L0 `4 → 11`）** 并签发对外 **v0.4 Skill**。重型维测看板、历史趋势与同步录屏回放继续按计划归入后续 Console 阶段。

---

## 9. 2026-12-10 Wave 1 启动（`B1` 10 行全参数化资产包）与 Wave 0 关键决策复核

按维护者「直接启动 Wave 1，并确认 Wave 0 是否存在关键决策项」指令，云端已完成 **Wave 1 (`B1` 10 行非控车基线扩面)** 参数化资产与候选判据建档，并完成 Wave 0 遗留决策项复核：

1. **Wave 1 `B1` 10 行 1:1 映射建档（零历史回归破坏、全量 `vpd_ready` 能力前置）**：
   - 新建 9 条参数化 `draft` 用例 `TC-QK-250`~`TC-QK-258`（配已有全参数化 `TC-QK-242` v7），在 `data/suites/biz_wave1_b1_candidates.json` 与 `data/case_roles.json` 中 1:1 绑定 10 月基线 `OCT-UI-04/20/34/35/38` 与 `OCT-RT-01/03/04/05/06`（含 7 条 L0、2 条 L1、1 条 L2），`capability_adopted_cases` 从 `3/43` 跃升至 **`12/52`**，且零改动既有 F03 历史用例与 `11` 条已批准回归资产。
   - 新增 6 项泛化/限定作用域目标（`targets.json` 诚实标注 `status: unverified` 待首跑校准）及 `runtime_data.py` 对 `target_floor` 参数的 XPath 注入 fail-closed 护栏。
   - 新增 8 条 `unconfirmed` 候选产品判据 `K-QK-W1-UI20/UI34/UI35/UI38` 与 `K-QK-W1-RT01/RT03/RT05/RT06`（严格不越权自确认，离线回放诚实输出 `pending`）；`TC-QK-250`（`OCT-UI-04`）与 `TC-QK-242`（`OCT-RT-04`）已直接复用已确认判据 `K-QK-013`/`K-QK-TC-004`/`K-QK-IDX-242`。
2. **Wave 0 关键决策项全部确认落地（2026-12-10 维护者拍板 `W0-DEC-1/2/3`，Wave 1 判据签字与晋级静待实机执行）**：
   - **W0-DEC-1（已确认并落地）**：维持 `run`/`suite`/`explore` 结束默认不调用 `-r` 恢复（规避 `#136` 实机 HarmonyOS `power-shell timeout -r` 恢复失败），并将 `keep_awake`（`--keep-awake MIN`，亮屏解锁保护 `require_unlocked=True`）同步补入交互单步命令 `observe`/`act`。
   - **W0-DEC-2（已确认并落地）**：对外 v0.4 放行门槛锁定为 Wave 0 真机抽验 + `#376/#344/#377` + `TC-QK-242` v7 + Wave 1 `B1`；`#343`（启境等 Image 型车名）明确列为 v0.4 已知限制转 v0.5，`#64`（未登录冷启验关）不阻塞 v0.4 发布。
   - **W0-DEC-3（已确认并落地）**：`SKILL.md` 版本号暂维持 `v0.1`，待 Wave 1 真机验收收口切 v0.4 tag 时统一升至 `v0.4`；单文件离线 `report.html` 暂保持原图 PNG 内联保真。
   - **Wave 1 节奏约束**：2026-12-10 建档期保持 8 条 `K-QK-W1-*` 为 `unconfirmed`、`TC-QK-250~258` 为 `draft`；**2026-12-24 更新**：基于 `HOP-AL00`（`qiankun_hm 2.0.5.200`）真机实测回执，维护者已批量签字确认全部 8 条 `K-QK-W1-*` 判据（`K-QK-W1-RT06` 按当前算路结果卡片口径确认），并将 `TC-QK-250~258` 晋级至 `candidate`；随后 `TC-QK-251~258`（8 条）已完成 `HOP-AL00` 2× 真机重放并正式晋级 `regression`（乾崑业务回归升至 `19/32`，全库回归 `21` 条）；**2026-12-25 更新**：`TC-QK-250`（`v2`，hash `aa3b0b9d8122`）在 `HOP-AL00` 实测 `run-20261224-213443-3ce5` 通过（5/5，`overview_btn` 实读「回自车」），经维护者人工核对用例审阅卡与截图后通过 `--human-verified` 直通晋级 `regression`，乾崑业务回归达成 **`20/32`**（`business_vpd_core = 11/22`、`business_k89_map = 9/10`；全库回归 **`22`** 条，达成 `v0.5 ≥ 20` 条目标）；`TC-QK-242` v7（涉及 `user_data` 标签写回与恢复）暂缓。

---

## 10. 2026-12-22 主干演进与架构棘轮对账（锚定 `main @ b67ddb1`）

- **已合入工程交付（PR `#389` + `#391–#396`）**：
  - [PR #389](https://github.com/amazing-fish/ghost_VPD/pull/389) 补齐 `observe`/`act` 亮屏解锁态自动保活（`>10min`）；[PR #391](https://github.com/amazing-fish/ghost_VPD/pull/391) 加固漂移隐私清理、依赖 fail-fast 与损坏观测检测；
  - [PR #392](https://github.com/amazing-fish/ghost_VPD/pull/392)（D4）落地 `suite` 分级熔断（`case_isolated` / `fatal_device` / `fatal_suite`）；
  - [PR #393](https://github.com/amazing-fish/ghost_VPD/pull/393)（`PR-W1`）落地 `report_model.py` 5 类报告单源 MD/HTML 同构与 `report-for-human@v2.1.0` 分离红线；
  - [PR #394](https://github.com/amazing-fish/ghost_VPD/pull/394)（`PR-W2`）落地 Console 只读工作台、`verify=delta`（4 KiB 锚点）与平台无关 `FRAME_SOURCE_FACTORIES`；
  - [PR #395](https://github.com/amazing-fish/ghost_VPD/pull/395) 修复 `motor_hm` `module:ability` 启动拆分（`TC-HM-S01`）与展开态 `obs-0009` `qk_car_select` 分支；
  - [PR #396](https://github.com/amazing-fish/ghost_VPD/pull/396) 修复全量 CI 4 处回归、`/api/handoffs` 嵌套来源解析、`run`/`explore`/`session` 损坏观测回退透传、`HdcDevice` `bundle` 校验与全量 `VPD_SECRET_*` 剥离、Console URL token 清除/流安全头/符号链接防护及 `#376` 纯 Image `_confirm_car` VIN 重验。
- **当前实时基线（`main @ b67ddb1`）**：
  - **资产库存**：全库 `52` 条用例（`13` `regression`、`30` `draft`、`9` `exploration_record`），业务回归 **`11/32`**（`business_k89_map = 9/10`、`business_vpd_core = 2/22`）+ `framework_smoke = 2/10`；`cap_adopted = 12/52`；十月 OneBox 基线 **`150` 行**；开放 Issue 共 **`22` 条**（`5` 条活跃 v0.4：`#390/#343/#376/#377/#344`）。
  - **结构熵棘轮实测**：`engine=55 files / 25821 LOC | SCCs=0 (0 modules) | deferred_internal=43 (all=80) | app_literals=20 | screen_literals=0 | cap_adopted=12/52 | dead_configs=0`（`--check-ratchet` 全绿）。
  - **路线与冻结边界**：平台路线明确为 **Harmony 优先（OpenHarmony / HarmonyOS NEXT），后续演进 iOS / Android**（冻结列表中的多平台驱动涵盖 iOS/Android，待 v0.4 收口后按 `FRAME_SOURCE_FACTORIES` 与平台无关设备契约推进）；`#254`（WeLink 通知）继续冻结并归属独立 `welink-local-agent-bridge`；Console 写操作（`/api/handoffs` claim/resolve 与 `/api/input` 安全策略联锁）归属 v0.5 / NK3 `PR-W3`。

---

## 11. 2026-12-23 `v0.4.0` 正式切版收口与诚实边界（锚定 `main @ 3c8512c`）

在 `main @ b67ddb1` 基础上连续合入收口批次 [PR #398](https://github.com/amazing-fish/ghost_VPD/pull/398)（`A1` 已确认规则解除过严版本锁定、`B1` 运行期经验候选隔离至 `runs/.experience-candidates/`、`E3-3` `unlock --status`/`--clear-guard`、`E3-4`）、[PR #399](https://github.com/amazing-fish/ghost_VPD/pull/399)（`E1`/`E1b` `suite --data KEY=VAL` 异构分派与车架号无关 `v04_qiankun_regression`、`E2` 声明式不支持停车场 `environment_block`、`E3-2` D4 报告摘要与 64 位可领取 `event_id`）及 [PR #400](https://github.com/amazing-fish/ghost_VPD/pull/400)（原子能力 `/api/handoffs` `events.jsonl` 符号链接安全有界回退、`capability_end` 非敏感 `reason`、`login_block_texts` 未登录识别及 `_ensure_car_tab` `out_of_app`/前台查询失败保护）后，切出 **`v0.4.0`**（`__version__ = "0.4.0"`，`SKILL.md` / `README.md` / `cli.py` 升至 `v0.4`）。

- **真机已核验（Real-Device Verified，不虚构任何未实测结论）**：
  - **SGT-AL10**：`qiankun_hm` K89 文本车名 `9/9 PASS` + `switch-vehicle` + `TC-QK-230` v6（`requires_capabilities: vpd_ready`）`4/4 PASS`，主干维持 **`11/32`** 已批准正式业务回归（全库 `52` 条用例：`13` `regression`、`30` `draft`、`9` `exploration_record`，`cap_adopted=12/52`）；
  - **HOP-AL00（[`#390`](https://github.com/amazing-fish/ghost_VPD/issues/390) c10 实机回执 @ `5664cbe`）**：`B1` 运行期经验候选全量隔离至 `runs/.experience-candidates/` 且工作树 `git status` 洁净、`E1`/`E1b` `suite v04_qiankun_regression --data vin_tail=...` 顺序与异构参数路由（前 9 条自动注入、第 10 条 `TC-QK-230-SPOT-NAME` 为空）通过、D4 `case_isolated` / `deferred_handovers` 与 `E3-2` `report.md`/`report.html` 完整 64 位 `event_id` 摘要通过、`E3-3` 只读查询 `unlock --status`（`status=clear, exists=false`）通过、Console `keep_awake` 15 min 覆盖（`900000ms`）与退出恢复原超时（`600000ms`）及 `/api/handoffs` 回环校验通过（本机 `motor_hm` 为未登录 `3.0.3.200`，未覆盖 `3.0.4.241` 跨版本真机签收）。
- **离线 CI 已核验（Offline CI Verified）**：
  - **AST 结构熵棘轮**：`python3 scripts/audit_entropy.py --check-ratchet` **PASS**（`engine=55 files / 26430 LOC | SCCs=0 (0 modules) | deferred_internal=43 (all=80) | app_literals=20 | screen_literals=0 | cap_adopted=12/52 | dead_configs=0`）；
  - **资产就绪度**：`vpdtest case readiness` **52/52 present**，`analysis_errors=0`、`inspection_errors=0`；
  - **全量离线测试**：Tier-0 快速门禁 **297 passed**；全库 3 分片离线 `pytest`（覆盖全部 **221** 个 `tests/test_*.py` 文件，73 + 74 + 74）**5,114 passed, 23 skipped, 0 failed**，完整覆盖 `A1` 跨版本已确认规则解锁（`K-MOT-001/002`、`K-QK-004`）、`E2` 声明式不支持停车场 `blocked / environment`、`E3-3` 完整 `unlock --status`/`--clear-guard`，以及 PR `#400` 原子 `/api/handoffs` 与未登录/`out_of_app` 导航止损路径。
- **诚实转入 `v0.5` 的已知限制（Known Limitations Carried to `v0.5`）**：
  - `#343/#376` 纯 Image 车名路径真机样本核销（**任意真机即可，不绑定折叠屏**）；
  - `#377/#344` 真机冒烟验关与 `E2` 在真实不支持 VPD 停车场中的现场命中复验；
  - `HOP-AL00` 展开态登录面板 `Scroll` 裁切导致手机号输入框 `partially_visible`（`visible_fraction ≈ 0.295`）；
  - `motor_hm` 未登录态 `settings` 状态识别、`3.0.4.241` 已登录态冒烟复测及登录能力（`#247/#332/#333`）；
  - `TC-QK-242` v7 与 Wave 1 `B1`（`TC-QK-250~258`）实机执行后晋级、画面层 OCR（`#347`），以及精简 **`PR-W3`**（仅限鉴权 `POST /api/handoffs/<id>/claim|resolve` 与 Console 队列提示条，不含原始 `/api/input` 安全联锁与热点圈复杂度拆解）；另按维护者 2026-12-25 审阅反馈，将本地执行报告（`report.md` / `report.html`）信息密度与结构层次精简重构（减少重复截图行与冗余段落）记入后续版本优化。`#254`（WeLink 通知）继续冻结并归属外部 `welink-local-agent-bridge`。

---

## 12. 2026-12-25 `v0.4.1` 回归套件打包收口与 `v0.5.0` 里程碑重构

- **`v0.4.1` 核心交付（`__version__ = "0.4.1"`，在 `v0.4.0` 上增量合入 PR `#403–#417`）**：
  - **双层乾崑回归套件**：`v04_qiankun_regression` 扩充至 **14 条**免场地参数日常回归（`TC-QK-240/241/243–250/252–254` + `TC-QK-230-SPOT-NAME`，仅需 `--data vin_tail=<尾号>`）；新建 `v04_qiankun_full` 涵盖全部 **20 条**已晋级乾崑正式回归（全库回归 **22 条**，含 2 条鸿蒙智行冒烟）。
  - **稳定性与可用性闭环**：`HOP-AL00` 展开态登录/城市/搜索 `Scroll` 裁切修复（PR `#404/#406/#407/#408`）、`policy-0.11` 基础默认自动登录（PR `#415`）、「数字钥匙开通邀请」自动点「取消」与导航安全重试（PR `#416`）、轻量人工看图直通晋级 `--human-verified` 与顶部「用例审阅卡」（PR `#414`），以及 `TC-QK-250` 晋级（PR `#417`）。
- **`v0.5.0` 三层里程碑重构**：
  - **`v0.5.0`（活跃 11 单 · 4 主线）**：① 体验与工作台（本地报告精简重构 + 精简 `PR-W3` 交接写操作）；② 乾崑验关（`#377`、`#344`）；③ 乾崑扩面与画面层（`#136` 含 `TC-QK-242` v7、`#347`、`#346`）；④ 鸿蒙智行闭环（`#247`、`#332`、`#333`、`#402` 收敛至 `motor_hm`）。
  - **`Backlog / Frozen (v0.6+)`（11 单）**：6 条冻结 Stop-Doing（`#54/#58/#82/#134/#142/#254`）、2 条暂缓（`#109/#56`）与 3 条历史尾单（`#64/#111/#135`）。
  - **无里程碑外部产品观察单**：[`#413`](https://github.com/amazing-fish/ghost_VPD/issues/413)（乾崑 `2.0.5.200` 自车态重进按钮错显「回自车」，不阻塞 `v0.5.0`）。

---

## 13. 2026-12-25 `v0.4.2` 全量回归自发现与套件缺参隔离

- **根因收口（`__version__ = "0.4.2"`）**：针对 `v0.4.1` 验收暴露的 4 层参数化与套件耦合缺陷（`v04_qiankun_full` 因 `TC-QK-230` 缺少 2 个收藏参数而整体拒跑）：
  1. **安全引用扩展**：顶层命名目标 `target_params`（仅限 `tap`/`read`/`input` 且目标策略显式声明 `${param:<k>}`）支持 `${read:<step_id>}`，并在设备动作前强制执行 XPath 注入/控制字符 fail-closed 护栏（`read_source_unsafe_param`）；继续拒收前向引用、内联 `target`、`within`、`test_data`、`cleanup` 与 `flow` 子步骤引用。
  2. **套件缺参单条隔离**：新增 `runtime_data.prepare_suite_isolated()` 并接入 `cmd_suite()`；仅当部分用例缺少专有 `--data` 参数时将其单独隔离为 `blocked / environment`（零设备调用、不触发 D4 熔断），其余就绪用例正常执行；未知参数名、非法参数值及所有需参用例均缺参数时仍以退出码 `3` 提前拦截。
  3. **6 条回归用例全自发现**：新增 7 个通用自发现定位目标（`qk_home_floor_unselected_btn`、`qk_home_floor_any_btn`、`qk_search_result_title_by_name`、`qk_search_route_btn_by_name`、`qk_home_fav_first_waypoint_panel_btn`、`qk_waypoint_panel_name`、`qk_waypoint_panel_floor`），升级 `TC-QK-251/255/256/257/258`（v2）与 `TC-QK-230`（v7），移除全部 11 个手工场地/`poi_id` 参数。**`v04_qiankun_full`（全部 20 条）现仅需 `--data vin_tail=<尾号>` 一键执行**（19 条接收 `vin_tail`，`TC-QK-230-SPOT-NAME` 接收 `{}`）。

---

## 14. 2026-12-25 `v0.4.4` 套件集中归档、单页总览报告与 `K-QK-FAV-001` 收藏面板判据

- **交付内容（`__version__ = "0.4.4"`）**：
  1. **套件子运行集中归档**：`cmd_suite()` 通过 `run_case(..., runs_dir=sstore.dir / "cases", run_id=child_dir_name)` 将所有子用例目录收归 `runs/<suite_id>/cases/<01_CID>/`（多设备自动附加 `_d<idx>` 后缀），消除顶层 `runs/run-*` 散落；`ExperienceStore` 继续锚定 `ws.runs_dir`，保持 B1 经验候选隔离。`row["run_rel"] = "cases/<child>"`、`row["run_id"] = "<suite_id>/cases/<child>"`，`report_model.py`、`report.py`、`report_html.py`、`console/progress.py` 与 `console/page.html` 同时兼容新嵌套目录与历史平铺 `../run-*` 套件。
  2. **单页离线套件总览报告**：`suite/report.html` 升级为单文件审阅中心：汇总表点击用例 ID 直达对应展开卡片，内置筛选按钮（`全部 / 仅看异常 / 通过` + `全部展开 / 全部折叠`），异常用例默认展开、通过默认折叠，每张卡片内嵌判定依据、用例审阅卡（目标/前提/步骤/预期）、关键实读数据、逐条断言结果与 base64 内联截图（支持灯箱放大），并保留子报告 `cases/<child>/report.html` / `report.md` 相对链接。
  3. **产品缺陷显式判定与回退规避**：基于维护者 2026-12-25 在 `HOP-AL00`（`qiankun_hm 2.0.5.200`）真机复核确认（「1号停车点」点击冒号无法选中并退化为无「编辑」的未收藏 POI 面板属产品缺陷），新增并签字确认规则 **`K-QK-FAV-001`**；移除 `qk_waypoint_panel_floor` 的 `v0.4.3` 兼容回退策略 3（保留 `qk_home_fav_first_waypoint_name` 与 `TC-QK-258` `until_not_text`），并将 `TC-QK-230`（v9）、`TC-QK-230-SPOT-NAME`（v3）、`TC-QK-255`（v3）、`TC-QK-257`（v3）、`TC-QK-258`（v4）的收藏面板开启步骤统一设为 `expect_text: "编辑"` + `oracle_refs: ["K-QK-FAV-001"]`。命中退化缺陷时稳定输出 `failed / product` 而非 `pending`。
  4. **小幅健壮性完善**：`verdict.py` 无规则兜底理由明确注明「动作已下发但无已确认产品规则，保守判待确认」；`execute.py` `_monitor` 的 `until_text_gone` 分支补充 `not until_blocked` 守卫（回应 Gemini PR `#422` 审查备注）。

---

## 15. 2026-12-26 `v0.4.5` 多场景/多路点支持、单页报告瘦身与保活默认自动恢复

- **交付内容（`__version__ = "0.4.5"`）**：
  1. **同一用例多场景/多路点核验**：`runtime_data.py` 支持可选运行参数默认值（`{"runtime": true, "default": "..."}`）及 `spot_index` / `waypoint_index`（正整数 `1..99`）；`targets.json` 新增 `qk_home_fav_spot_panel_btn_by_index`、`qk_home_fav_waypoint_name_by_index`、`qk_home_fav_waypoint_panel_btn_by_index`；`TC-QK-230` 升至 `v10`（默认 `1`，兼容零额外参数调用）；`cmd_suite()` 支持 dict 条目 `{"id", "scenario", "data"}`（子目录形如 `01_TC-QK-230__wp1` / `02_TC-QK-230__wp2`），新增 `v04_qk230_waypoints.json` 同轮并列验证第 1 与第 2 个收藏路点（严禁掩盖第 1 个已知缺陷）。
  2. **离线 HTML 报告瘦身（约 120 MB → ~2–3 MB）**：`report_html.py` 的 `render_evidence_gallery()` 按 `(obs_id, screenshot, status)` 合并去重同一观测帧的多条证据卡片；`_encode_inline_image()` 对超过 `120 KiB` 的截图在内联时缩放至最长边 `≤ 960px` 并转 JPEG（质量 `78`），磁盘原始 PNG 保持无损、小图（`≤ 120 KiB`）保持原样。
  3. **熄屏保活默认自动恢复**：`cli.py` 与 `commands.py` 将 `run` / `suite` / `explore` 的 `restore_keep_awake` 默认设为 `True`（保留 `--restore-keep-awake` 并新增 `--no-restore-keep-awake` 可选关闭），避免长套件结束后残留 `OverrideTimeout`。

---

## 16. 2026-12-26 `v0.4.6`（Stage A）与 `v0.5.0` P0–P3 节奏定标

- **交付内容（`__version__ = "0.4.6"`）**：
  1. **单源证据分组与报告精简分层（关单 `#419`）**：`report_model.py` 新增纯视图辅助函数 `group_evidence_items()`，`report.py` 与 `report_html.py` 复用同一分组逻辑（共享同帧的多条断言合并为单行/单卡）；`report.py` 将摘要、审阅卡、截图与发现前置，元数据表后移并省略空 `首次异常`；`report_html.py` 将元数据、已完成清理、空发现（通过态）与空 `首次异常` 默认折叠。
  2. **Console「结果总览优先」视图（`console/page.html`）**：首次加载自动选中最新运行/套件；`suite` 概览替换为结构化 KPI 胶囊、筛选条（`全部 / 仅看异常 / 通过`）、着色结果表（含 `scenario` 标签）与 D4 提示块；`run` 概览展示精简审阅卡；主报告按钮升为 `btn-primary`；关键点画廊按同帧去重。
  3. **精简日常自然语言 `SKILL.md` 与护栏说明**：新增 4 步日常自然语言工作流（探查 → 人话确认卡 → 执行与探索判断 → 控制台看结果），明确探索态重名自主选择 vs 回归同行绑定 vs `user_data` 重命名确认护栏；工作机固定目录约定收敛至 `C:\work\ghost_VPD`。
- **`v0.5.0` 确认节奏（P0 → P1 → P2 → P3）**：
  - **P0**：Stage B 控制台「任务确认卡 + 受控启动/停止」（[`#425`](https://github.com/amazing-fish/ghost_VPD/issues/425)）；
  - **P1**：乾崑 `TC-QK-230` 重名收藏搜索结果行消歧（[`#426`](https://github.com/amazing-fish/ghost_VPD/issues/426)）与 `#377/#344` / `E2` 边界验关；
  - **P2**：鸿蒙智行登录与状态闭环（`#247/#332/#333/#402`）+ 乾崑扩面（`#136`，含 `TC-QK-242` v7）；
  - **P3**：画面层离线 OCR（`#347/#346`）。

---

## 17. 2026-12-26 `v0.4.7` 控制台操作台重构、交接处理引导与窄屏车辆列表滚动上限

- **前置修复**：[PR #428](https://github.com/amazing-fish/ghost_VPD/pull/428)（`6b0828c`）上线 `unlock` 守卫自愈——当实测 `screen_locked() is False` 或配置 PIN 变化（加盐 SHA-256 + `hmac.compare_digest`）时自动清理过期 `pin_rejected` 守卫文件。
- **`v0.4.7` 交付内容（`__version__ = "0.4.7"`）**：
  1. **控制台双栏布局与操作引导（`console/page.html`）**：桌面端左侧固定「投屏 + 运行记录」、右侧「结果总览 + KPI 卡片（套件总评 / 通过 / 异常与阻断 / 耗时与保活）」，原始运行细节默认折叠至 `#raw-detail-fold`；顶部新增「使用说明」抽屉（`#p-help` / `#help-drawer`）。
  2. **待人工交接动作中心**：卡片直显中文状态标签（`待处理 / 已领取 · 待收尾 / 已归档`）、关联运行 ID、发生时间与原因摘要；新增快捷按钮「查看关联运行」「✓ 已解决」「已知晓（归档）」「领取」，并将自定义状态/备注/ID 复制收进「更多选项」；顶部支持「仅看待处理 / 全部记录」筛选与「一键全部标为已知晓」。
  3. **窄屏车辆列表滚动上限**：`vpd_nav.py` 将 `switch_vehicle_app` 的顶部回滚与全列表扫描上限由 `6` 提升至 `_VEHICLE_LIST_MAX_SWIPES = 10`（维持 `settle_unchanged=2` 唯一性确认标准不放松），避免窄屏直板机（如 `5MT0225B05000904`）在 6 页内误报未触底。
  4. **日常工作流默认体验**：`SKILL.md` 明确默认回复语言与用户提问一致，且向用户打开控制台时默认不传 `--view-only`；`docs/USER_MANUAL.md` 补齐「VPD 控制台操作说明」。

---

## 18. 2026-12-26 `v0.4.8` 滚动触底确认修复、默认尾号唯一快切与取消强制中文

- **`v0.4.8` 交付内容（`__version__ = "0.4.8"`）**：
  1. **滚动触底确认修复（`capability_runtime.py`）**：`scroll_to_edge` 与 `bounded_scroll_scan` 新增 `_init_edge_state` / `_advance_edge_state`——集合签名改为累计已见元素并按 `issubset(seen_items)` 判定停滞（兼容 ArkUI 弹性回弹露出边缘已见卡片）；瞬态不可用帧仅清零 `unchanged` 而不丢弃 `seen_sig`/`seen_items`；空签名不误计为停滞；接近 `max_swipes` 且 `unchanged > 0` 时允许补完剩余确认滑动（`max_total = max_swipes + max(0, settle_unchanged - 1)`），无限滚动仍精确停在 `max_swipes`。
  2. **默认 VIN 尾号唯一、命中即选（`vpd_nav.py`）**：`switch_vehicle_app` 新增可选参数 `verify_unique: bool = False`。默认模式下保留同页歧义/单卡多 VIN 与点击接收容器安全校验以及同名/纯图片回读核验，但不再强制回滚顶部和全列表查重；已在列表页命中目标时 0 次滚动直接点击，否则下滑找到即停即选，仅在显式传入 `verify_unique=True` 时执行全列表查重。
  3. **取消强制中文要求（`SKILL.md`）**：移除 `SKILL.md` 中“与用户提问语言保持一致（中文提问则用中文回复）”的强制约束；保留控制台默认不加 `--view-only`。

---

## 19. 2026-12-26 `v0.4.9` 单在线手机自动切换与全链路留痕

- **`v0.4.9` 交付内容（`__version__ = "0.4.9"`）**：
  1. **只读在线设备枚举（`devices/harmony_hdc.py` & `devices/__init__.py`）**：新增 `list_hdc_targets()`（复用脱敏子进程边界，过滤空输出/`Empty`/`Offline`，发现失败返回 `None`）及顶层导出 `list_online_devices(backend="hdc")`。
  2. **唯一在线设备自动切换（`workspace.py`）**：`Workspace.resolve_device_spec()` 在未指定设备或指定/配置 `hdc:<serial>` 离线且当前仅 1 台手机在线时，自动切换至该设备并附带 `device_switch` 元数据（绝不继承离线设备的 `unlock_pin_layouts`）；多台在线时拒绝猜测。`replay:` 与 `hdc:` 精确路径保持原行为不变；`unlock --status/--clear-guard` 仍保持离线精确守卫查询不自动切换。
  3. **全链路留痕**：`runner.py`、`commands.py`（`doctor`、`unlock`、`login`、`switch-vehicle`、`enter-vpd`、`search-spot`、`start-plan`、`sysdiag`、`observe`、`act`、`suite`、`console`）、`explore.py` 与 `report_model.py`（新增「设备自动切换」元数据行）统一写入 `device_auto_switched` 事件与 `device_switch` / `device_switches` 字段。

---

## 20. 2026-12-28 `v0.4.10` 乾崑 `2.0.5.300` 搜索入口文案适配与切换来源归因修正

- **`v0.4.10` 交付内容（`__version__ = "0.4.10"`）**：
  1. **乾崑 `2.0.5.300` 搜索入口适配（`data/apps/qiankun_hm/targets.json` & `states.json`）**：依据 `run-20261228-102845-72ac obs-0033` 真机证据，在 `qk_search_entry`、`qk_spot_input` 精确等值 XPath 中增补 `搜车位号、电梯设为终点`（支持 `@text`、`@description`、`@hint`），并同步加入 `qk_vpd_home.require_any_text`，保留全部跨文案歧义拒绝与禁用文本护栏。
  2. **`device_switch.source` 归因修正（`runner.py` & `commands.py`）**：`run_case` 与 `cmd_console` 改为把原始 `device_spec` / `a.device` 交给 `Workspace.device()`（兼容 `FakeWs`），使未传 `--device` 而回退自 `config.local.json` 时精确记录 `source="config"` 而非 `"cli"`。
- **工作机真机验收结果（2026-12-28）**：`hdc:2SR0225303002019`（HUAWEI Mate XT 折叠态，唯一在线设备，`device_switch.source="config"`）单轮实测 `TC-QK-250` 通过（`run-20261228-140813-17ce`、`A1–A5` 全过），`v04_qiankun_regression` **`14/14` 全通过**（`suite-20261228-140947-04bd`，787.02s，`not_run=0`，14/14 截图 `ok`，`keep_awake` 已恢复）。

---

## 21. 2026-12-28 `v0.4.11` 控制台易用性与无图脱敏快照导出，及 `v0.5.0` 版本化文案治理

- **`v0.4.11` 交付内容（`__version__ = "0.4.11"`，`vpdtest/console/page.html`）**：
  1. **一键导出脱敏无图 HTML 快照（`#p-export-html` / `buildSanitizedSnapshotHtml`）**：基于纯递归 DOM-to-HTML5 序列化（零 `innerHTML` / `outerHTML`），剔除 `<script>`、`<noscript>`、`nonce`、`src`、`srcset`、内联事件属性及表单值，把 `<img>` 替换为含 alt 与尺寸的 `.snapshot-img-placeholder`，脱敏 `?token=` 与字面量会话 token，保留 `<style>` 与当前已渲染 DOM 供离线复盘控制台布局。
  2. **控制台布局与噪声收敛**：`renderRuns` 在「最近 40 条」视图默认隐藏 `kind === "console"` 会话并提供 `#runs-toggle-console` 计数开关（「全部历史」过滤逻辑不变）；`pickDefaultRun` 自动选中最新非控制台测试记录；`#screen-toggle` 支持折叠投屏并收紧 `#screen img` 高度（`min(46vh, 420px)`）；`renderWorkbench` 展示真实标题/结论徽标/运行 ID，移除重复 `.wb-suite-pills` 并按标签页与证据数条件渲染截图区。
- **`v0.5.0` 版本化 UI 文案校验原则（见 [#433](https://github.com/amazing-fish/ghost_VPD/issues/433)）**：
  - 将**导航定位**（`targets.json` / `states.json`，结构/ID 优先的多版本兼容回退）与**按版本 UI 文案断言**（`knowledge/items.json` 中带版本范围的 `expected_copy`）解耦。
  - 已确认版本区间强校验该版本预期文案（回退到旧文案须判 `failed / product`）；未登记的新 APP 版本出现文案变更时报告 `pending`（`version_copy_unconfirmed`）并附差异摘要，待人工按版本确认后再纳入确认区间。

---

## 22. 2026-12-28 `v0.4.12` 基于真实无图快照的控制台体验重整与 `start_event` 修复

- **`v0.4.12` 交付内容（`__version__ = "0.4.12"`）**：
  1. **修复单用例标题与进度丢失（`console/progress.py`）**：`_Scan` 新增 `start_event` 记录首个 `run_start` / `suite_start` / `explore_start` / `console_start` / `session_open` 事件，解决 `device_auto_switched` 占首行导致 `sc.head` 丢失用例名与进度条的问题。
  2. **套件发现列去重与实读回填（`report_model.py`）**：`build_suite_model` 按顺序对 `findings` 去重；对通过且无发现的用例依次回填实测读数（最多 3 条）或 `X/Y 项断言通过`。
  3. **控制台 6 项真实快照体验修复（`console/page.html`）**：套件视图精简为 `总览与用例表` / `关键点截图 (N)` / `事件尾行` 3 个标签并移除空标签；用例表按需隐藏空 `归因` 列并支持行内展开「目标 / 读数 / 断言 / 截图」；`local_retention_notice` 下沉为底部 `.wb-footnote` 提示；`收起投屏` 时 `.left-rail.screen-collapsed .runs` 自动拉高铺满左栏；`fmtMs` / `fmtKeepAwake` 转为中文可读时长与保活文案、运行卡片隐藏冗余 `已结束 · 历史记录` 徽标、截图卡清理重复状态后缀与 `页面：unknown` / `整屏：有` 噪声；顶部交接横幅新增 `#handoff-banner-ack` 一键归档全部。

---

## 23. 2026-12-28 `v0.5.0` Sprint 1 基线定标：通用不变量判失败、收藏夹冷启回归与 OneBox 双口径覆盖

- **关联追踪单**：[`#436`](https://github.com/amazing-fish/ghost_VPD/issues/436)（通用不变量 `K-GEN-002~005`、`K-QK-FAV-002` 与 `TC-QK-259`）、[`#437`](https://github.com/amazing-fish/ghost_VPD/issues/437)（OneBox 150 行双口径覆盖盘点、`30–40/150` 分波扩面与控车前置准备）。
- **已获维护者明确签字确认（2026-12-28）**：
  - 通用质量不变量（`generic_invariant`, `app: "*"`）：`K-GEN-002`（跨页数据一致性）、`K-GEN-003`（冷启防伪空态 / 加载态缺失）、`K-GEN-004`（可见可点交互入口语义响应）、`K-GEN-005`（正常联网无持久 `ui_alerts`）；
  - 产品规则（`product_rule`, `app: "qiankun_hm"`）：`K-QK-FAV-002`（账号存在已收藏项时，冷启动首次进入「收藏夹」不得显示「暂无收藏」）。
- **OneBox 10 月原表双口径基线（`case readiness` → `summary.onebox_baseline_coverage`）**：
  - 当前已批准业务回归 `20` 例对应 **去重 `19 / 150` 行（`L0 11 / 59`）**；`summary.business_regression` 既有契约键保持零改动。
  - `v0.5.0` 目标：分三波（Wave V5-1 / V5-2 / V5-3）推至 **`30–40 / 150`（`L0 25–28 / 59`）**，同步完成巡航控车免运动前置准备（`#437`）与版本化文案断言解耦（`#433`）。
  - 本轮新增 `TC-QK-259`（`draft`，映射 `OCT-UI-37`），业务资产总计 `33`、`requested = 53`、`approved_regression = 20`。
- **结构熵棘轮约束**：新增纯模块 `vpd_skill/vpdtest/invariants.py`（零 SCC、零函数内延迟导入、零 `app_id` / `screen_id` 硬编码字面量），持续保持 `SCC = 0`、`deferred_imports_internal ≤ 43`、`app_id_literal_lines ≤ 20`、`screen_id_literal_lines = 0`、`dead_config_keys = 0`。
