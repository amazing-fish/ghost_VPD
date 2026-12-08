# ghost_VPD · 收敛治理规则与结构熵棘轮（Convergence Governance）

> 审计锚点：`main@debff5c529dcfbad9fe36914a108eb2643707269`（对比基线 `281e42064e89419f1b73fb3291f36e7ea3d65fe8`）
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
  - 冻结 `#136` 24 行新语料扩写、`#108/#109` 产品口径拉锯、Console 调度/录屏、Android 驱动与 RSI 新规则；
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
- **KC-5（结构清零已达标 · 能力消费进入实测与裁定收口）**：`app_id` 硬编码 `41 → 20`、`screen_id` `10 → 0`、重复正则与死配置全部清零；`TC-QK-214`、`TC-QK-230`、`TC-QK-242` 已接入 `requires_capabilities: vpd_ready`（`capability_adopted_cases = 3/43`）。工作机实测暴露的 `vpd_ready`（`already_subpage=qk_spot_search`）与首步 `wait qk_vpd_home` 契约失配已单独立项 [`#377`](https://github.com/amazing-fish/ghost_VPD/issues/377)；同时云端基于第一性原理**拒收**工作机侧放宽 `TC-QK-230` 同行定位（删除 `within=qk_search_name_result_row`）并从搜索结果反填 `PR01` 的循环期望方案，`TC-QK-230` 维持 `draft` 待维护者裁定 **DEC-230** 后再与 `TC-QK-214`/`TC-QK-242` 推进 `10 → 13/23`。
- **KC-3 专项解冻例外（2026-12-07 · 维护者显式授权 [`#371`](https://github.com/amazing-fish/ghost_VPD/issues/371) `P1-blocker` · 已闭环）**：[PR #373](https://github.com/amazing-fish/ghost_VPD/pull/373)（[`c676621d`](https://github.com/amazing-fish/ghost_VPD/commit/c676621d3a7478cd422c4a0b4b85cc649c2c3996)）交付 B7/B6/B3 修复并已通过工作机 3/3 实机冒烟关单 `#371`；同轮 `#345` `version_diff` 诊断亦核验关单；现随 `10/23` 落盘正式转入 KC-5 实测收口与 L5 基线扩面阶段。
