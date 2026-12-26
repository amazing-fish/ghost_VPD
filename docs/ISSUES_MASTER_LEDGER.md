# ghost_VPD Issues 全量重整总台账（替代旧伞状单 #65 / #80）

> 最新主干对账：`main` @ [`3c8512c`](https://github.com/amazing-fish/ghost_VPD/commit/3c8512c995c90368a11a56e41a6592a46a26be25)（**`v0.4.0` 正式切版基线**，PR `#389` + `#391–#400` 已合入，当前共 **22 条开放 Issue**，详见文末第 9 节；配套收敛治理见 [`CONVERGENCE_GOVERNANCE.md`](CONVERGENCE_GOVERNANCE.md)）
> 初始重整基线：`main` @ [`debff5c5`](https://github.com/amazing-fish/ghost_VPD/commit/debff5c529dcfbad9fe36914a108eb2643707269)（PR `#337`，19 条开放 Issue 按四队列纳管；下方各节按时间顺序保留历次增量对账）。

## 一、重整前后盘点摘要

| 维度 | 重整前状态 | 当前状态（`main@debff5c5` 一手核验） | 核心变化 |
| --- | --- | --- | --- |
| 未关闭 Issues 总数 | 26 个（25 个无标签） | **19 个**（`#332/#333/#335/#336/#326` 为工作机实机新开/待验关单；7 单代码已合待验关） | 已实机 PASS 关停 `#321/#322/#324/#325/#328/#329/#330` 与非缺陷单 `#334` |
| 资产 `stale` 过期审核数 | 9 条（`TC-QK-240..249`） | **0 条**（11 份人审全部 `approved`） | `K-QK-IDX-240..249` 已去除 `app_version` 硬编码（`#335`），`TC-QK-240` 与 `TC-QK-230-SPOT-NAME` 解除 L4 静态阻断 |
| L4 正式业务回归覆盖 | `0 / 23` | **`0 / 23`**（`TC-QK-240/230-SPOT-NAME/243/244` 4 条仅缺真机重放；6 条已审 K89 仅缺 2.0.4 纯 JSON 重绑） | 零引擎代码变动即可由 Track 1（`3~4/23`）+ Track 1.5（`9~10/23`）实现破零与放量 |
| 引擎结构熵棘轮（`audit_entropy.py`） | `72` 延迟导入 / `12` 模块 SCC | **`104` 延迟导入 / `2` SCC（`5+6=11` 模块）** | 已通过 `test_module_layers.py` 锁定上限只降不升；待 Track 1 破零 `≥ 3/23` 后由 Track 2 偿债压缩 |

## 二、已闭环关单清单（18 个，均已实机或治理确认关闭）

| Issue | 原标题摘要 | 关单分类 | 核验依据 / 承接去向 |
| --- | --- | --- | --- |
| [#329](https://github.com/amazing-fish/ghost_VPD/issues/329) | `motor_hm` 顶号按钮匹配 `matches=2` 与顶号文案漏识别 | **已实机 PASS 关单** | [PR #331](https://github.com/amazing-fish/ghost_VPD/pull/331) 合入后工作机 `7b79cc17` 实测 `login-20261202-121503-93e0` `confirm_kick ok` + `login-20261202-121847-878e` 惰性 `logged_in` |
| [#330](https://github.com/amazing-fish/ghost_VPD/issues/330) | `switch-vehicle --vin-tail` 允许超过 6 位且先建连 | **已实机 PASS 关单** | [PR #331](https://github.com/amazing-fish/ghost_VPD/pull/331) 合入后工作机 `7b79cc17` 实测 `--vin-tail 1234567` 建连前拒止（`runs 291 -> 291`） |
| [#328](https://github.com/amazing-fish/ghost_VPD/issues/328) | `motor_hm` 冷启动瞬态空屏被误计入导航跳数 | **已实机 PASS 关单** | [PR #331](https://github.com/amazing-fish/ghost_VPD/pull/331) 合入修复；后续权限/隐私遮挡拆出至 [#333](https://github.com/amazing-fish/ghost_VPD/issues/333) |
| [#324](https://github.com/amazing-fish/ghost_VPD/issues/324) | 2026-12-01 工作机系统弹窗与登录对照验收记录 | **已实机 PASS 关单** | [PR #331](https://github.com/amazing-fish/ghost_VPD/pull/331) 完成精简收尾与 `pick_dismiss` 精确按钮选择 |
| [#325](https://github.com/amazing-fish/ghost_VPD/issues/325) | `motor_hm` `login` `launch` 失败与 dict 凭据校验 | **已实机 PASS 关单** | [PR #327](https://github.com/amazing-fish/ghost_VPD/pull/327) 合入并经工作机 6 步实测通过 |
| [#322](https://github.com/amazing-fish/ghost_VPD/issues/322) | `search-spot` 缺提交检索 + `enter-vpd` 停子页误判超时 | **已实机 PASS 关单** | 工作机实测 `search_spot` `found` + `enter_vpd` `already_subpage actions=0 (2.61s)` 通过 |
| [#321](https://github.com/amazing-fish/ghost_VPD/issues/321) | `start-plan` 默认车位被 `task_action_labels` 误杀与「停车点」歧义 | **已实机 PASS 关单** | [PR #323](https://github.com/amazing-fish/ghost_VPD/pull/323) + [PR #327](https://github.com/amazing-fish/ghost_VPD/pull/327) 合入后工作机实测 `planned / matches=1` |
| [#334](https://github.com/amazing-fish/ghost_VPD/issues/334) | `qiankun_hm` 协议勾选与登录结果误判（非产品缺陷） | **非缺陷关单（3 项加固已吸收）** | 确认为非产品 bug；3 项执行器加固（`check_protocol` 后置复核、`qk_login_btn` 精确 `Button`、自动消解「用户协议和隐私条款」）已并入 [PR #337](https://github.com/amazing-fish/ghost_VPD/pull/337) |
| [#257](https://github.com/amazing-fish/ghost_VPD/issues/257) / [#288](https://github.com/amazing-fish/ghost_VPD/issues/288) / [#308](https://github.com/amazing-fish/ghost_VPD/issues/308) / [#309](https://github.com/amazing-fish/ghost_VPD/issues/309) / [#316](https://github.com/amazing-fish/ghost_VPD/issues/316) / [#237](https://github.com/amazing-fish/ghost_VPD/issues/237) / [#45](https://github.com/amazing-fish/ghost_VPD/issues/45) / [#118](https://github.com/amazing-fish/ghost_VPD/issues/118) / [#65](https://github.com/amazing-fish/ghost_VPD/issues/65) / [#80](https://github.com/amazing-fish/ghost_VPD/issues/80) | Step 1 早期治理、跨屏/版本适配与退役伞状单 | **已归档关单** | 详见历次 PR（#286/#290/#292/#294/#306/#313/#315/#318/#319）与本台账队列拆解 |

## 三、保留活跃队列（共 19 个开放 Issue，按收敛轨道严格分流）

### 队列 A1：Track 1 已合代码待实机验关（7 个 —— 零代码改动，优先闭环）

| Issue | 目标标签口径 | 代码交付状态（`main@debff5c5`） | Track 1 工作机验收闭环动作 |
| --- | --- | --- | --- |
| [#335](https://github.com/amazing-fish/ghost_VPD/issues/335) | `P1-blocker`, `area:asset-corpus`, `status:code-ready-for-smoke` | [PR #337](https://github.com/amazing-fish/ghost_VPD/pull/337) 已移除 `K-QK-IDX-240..249` `app_version` 硬编码 | 复跑 `TC-QK-240`（+ `TC-QK-243/244`）各 2 次 `--record-replay`，实机验证 `A1=pass` 后关单 |
| [#336](https://github.com/amazing-fish/ghost_VPD/issues/336) | `P1-blocker`, `area:qiankun_hm`, `status:code-ready-for-smoke` | [PR #337](https://github.com/amazing-fish/ghost_VPD/pull/337) 已合入 `absent_pattern` 与 `optional_if_read_absent` 及 `R_FLOOR` 归一化 | 复跑 `TC-QK-230-SPOT-NAME` 2 次 `--record-replay`，验证 `L1层-车位` `passed` 后关单 |
| [#332](https://github.com/amazing-fish/ghost_VPD/issues/332) / [#333](https://github.com/amazing-fish/ghost_VPD/issues/333) / [#326](https://github.com/amazing-fish/ghost_VPD/issues/326) / [#247](https://github.com/amazing-fish/ghost_VPD/issues/247) | `P1-blocker`, `area:motor_hm`, `status:code-ready-for-smoke` | [PR #337](https://github.com/amazing-fish/ghost_VPD/pull/337) 已打通 `unobservable` 系统窗遮罩探测、位置/隐私良性弹窗消解与 `unlock_actions/capability_actions` 字段落盘 | 复测 `motor_hm` 冷启动/顶号无人值守 `logged_in` + 系统挑战即时 `action_required=true`，PASS 后成组关单 |
| [#64](https://github.com/amazing-fish/ghost_VPD/issues/64) | `P1-blocker`, `area:qiankun_hm`, `status:code-ready-for-smoke` | [PR #337](https://github.com/amazing-fish/ghost_VPD/pull/337) 已补齐协议复核、`qk_login_btn` 精确 `Button` 与隐私条款自动消解 | `qiankun_hm` 真机完整冷启动登录签收后关单 |

### 队列 A2：Track 1 + Track 1.5 关键路径业务资产主单（2 个）

| Issue | 标准化标签 | 收敛路径 |
| --- | --- | --- |
| [#135](https://github.com/amazing-fish/ghost_VPD/issues/135) | `P1-blocker`, `area:asset-corpus`, `status:code-ready-for-smoke` | Track 1 率先推进 `TC-QK-240/243/244` 破零；Track 1.5 纯 JSON 重绑 6 条已审 K89（`241/245..249`）推至 `9~10/23` |
| [#111](https://github.com/amazing-fish/ghost_VPD/issues/111) | `P1-blocker`, `area:qiankun_hm` | Track 1 推进 `TC-QK-230-SPOT-NAME` 达 `replay_verified → regression` 完成车位名称搜索闭环 |

### 队列 B：Track 3 暂缓与人工产品裁定（4 个 —— `approved_regression < 8/23` 前暂缓开发）

| Issue | 标准化标签 | 暂缓原因与后续最小决策点 |
| --- | --- | --- |
| [#56](https://github.com/amazing-fish/ghost_VPD/issues/56) | `P1-blocker`, `area:qiankun_hm`, `status:code-ready-for-smoke` | 关联 4 条 `oracle_facts` 锁死用例（`TC-QK-216/219/226/227`）另叠加 `review=pending` 与 `qk_vpd_fault_banner` AA 树盲区；暂缓新建事实总线，待 `8/23` 站稳后再评估最小实测提供者 |
| [#136](https://github.com/amazing-fish/ghost_VPD/issues/136) | `P1-blocker`, `area:asset-corpus`, `status:needs-human-ruling` | 24 行新语料扩写与 `C13–C28` 判据批量签字；在现有已确认业务资产落地至 `9~10/23` 前不扩盘子 |
| [#108](https://github.com/amazing-fish/ghost_VPD/issues/108) | `P2-product-ruling`, `area:qiankun_hm`, `status:needs-human-ruling` | 裁定金桥园区路点结果行「下车点 L1层」无编号属可选字段还是缺陷（影响 `TC-QK-230` 路点分支） |
| [#109](https://github.com/amazing-fish/ghost_VPD/issues/109) | `P2-product-ruling`, `area:qiankun_hm`, `status:needs-human-ruling` | 跟踪产品侧 VPD 空搜索结果整块空白无「未找到」提示缺陷（2.0.4.106 搜词返回公共 POI 差异待产品裁定） |

### 队列 C：显式冻结 Stop-Doing（6 个 —— `approved_regression < 8/23` 前硬冻结，当前 L4 首卡解锁 = `0`）

| Issue | 标准化标签 | 冻结说明（Track 3 解冻前提：`approved_regression ≥ 8/23` 且 KC-1~KC-5 达标） |
| --- | --- | --- |
| [#54](https://github.com/amazing-fish/ghost_VPD/issues/54) | `P2-hybrid-gesture`, `area:policy-review` | AVM 影像表面俯视按钮双路径死锁（不在现有 23 条 L4 用例首卡路径内） |
| [#142](https://github.com/amazing-fish/ghost_VPD/issues/142) | `P2-hybrid-gesture`, `area:qiankun_hm` | 5 车位收藏上限画面层 Toast AA 树不可读（仅次级影响深水区 `102/201`） |
| [#82](https://github.com/amazing-fish/ghost_VPD/issues/82) | `P2-hybrid-gesture`, `area:qiankun_hm` | 折叠态右缘几何裁剪适配（不在现有 23 条首卡路径内） |
| [#134](https://github.com/amazing-fish/ghost_VPD/issues/134) | `P2-hybrid-gesture`, `area:qiankun_hm` | `/bin/uinput -T` 双指缩放（pinch）手势原语（仅涉未建资产原表 3 行） |
| [#58](https://github.com/amazing-fish/ghost_VPD/issues/58) | `P2-hybrid-gesture`, `area:qiankun_hm` | 地图/3D 表面相对拖动实机校准（仅次级影响深水区 `102`） |
| [#254](https://github.com/amazing-fish/ghost_VPD/issues/254) | `P3-ops-tooling` | 需人工介入时经外部 bot 触发 WeLink 主动提醒（非核心覆盖路径，保持冻结） |

---

## 四、2026-12-07 增量对账与活跃队列更新（锚定 `main@d7f4be4d`）

> 增量基线：由 `debff5c5`（19 开放）推进至 [`d7f4be4d`](https://github.com/amazing-fish/ghost_VPD/commit/d7f4be4d435ba48ccbba039cca7b6d5cedbb5480) 并叠加本轮零引擎改动 PR。

### 1. 本周期关键指标实测对比

| 维度 | `main@debff5c5` (12-02) | `main@d7f4be4d` + KC-5 (12-07) | 核心变化 |
| --- | --- | --- | --- |
| 开放 Issues 总数 | 19 个 | **26 个**（-1 已关 +8 新增） | 队列 A1 `#336` 已实机 PASS 关单；新开 8 单（`#340/#343/#344/#345/#346/#347/#352/#355`）全量建账纳管 |
| 资产 `stale` 过期审核数 | 0 条 | **0 条**（11 份 `approved` / 0 过期） | `case readiness` 全库 43 条用例 `analysis_errors = 0` |
| L4 正式业务回归覆盖 | `0 / 23` | **`6 / 23`**（主干就绪待重放 `9 / 23`） | K89 已晋级 5 条（`240/241/243/244/249`）+ 核心 `230-SPOT-NAME`；`245/246/248` 已完成校准待补跑重放 |
| 引擎结构熵棘轮 | `2` SCC（`11` 模块）/ `104` 延迟导入 | **`0` SCC / `43` 延迟导入 / `0` 屏名硬编码** | Track 2 [PR #358](https://github.com/amazing-fish/ghost_VPD/pull/358)、[#361](https://github.com/amazing-fish/ghost_VPD/pull/361)、[#368](https://github.com/amazing-fish/ghost_VPD/pull/368) 净减 `41 LOC`；因 `#341/#349/#351/#354/#369` 累计 `ΔLOC = +205` 启动下一波引擎净增冻结 |
| 能力前置接入（KC-5） | `0 / 43` | **`3 / 43`**（草案接入） | `TC-QK-214/230/242` 接入 `requires_capabilities: vpd_ready`，待工作机实测晋级闭合回归指标 |

### 2. 新增 8 个开放 Issue 分类对账清单（`19 - 1 + 8 = 26`）

- **队列 A1/A2 验关推进中的前序闭环单**：[`#336`](https://github.com/amazing-fish/ghost_VPD/issues/336) 已在 `TC-QK-230-SPOT-NAME` 真机回归 PASS 后关单；`#335/#332/#333/#326/#247/#64` 与 `#135/#111` 随下轮工作机重放推进至 `9/23` 后成组收口。

| Issue | 当前队列归属 | 已合入主干 PR 进展 | 下一步唯一动作 |
| --- | --- | --- | --- |
| [#340](https://github.com/amazing-fish/ghost_VPD/issues/340) | **已闭环（CLOSED）** | [PR #366](https://github.com/amazing-fish/ghost_VPD/pull/366) + [PR #367](https://github.com/amazing-fish/ghost_VPD/pull/367) + `10/23` 晋级 PR | 4 处控件结构全部核验并随 `TC-QK-247`（`4e0e77132483`）晋级 `regression` 核销关单 |
| [#343](https://github.com/amazing-fish/ghost_VPD/issues/343) | Track 1.5 资产债（`needs-human-ruling`） | [PR #341](https://github.com/amazing-fish/ghost_VPD/pull/341) 已临时解除 `TC-QK-240/243/244` 选车阻断 | 若后续扩展启境等 `Image` 车型，按 OH-7 策略在用例/选择器层统一收敛 |
| [#344](https://github.com/amazing-fish/ghost_VPD/issues/344) | 队列 A1 待实机验关 | [PR #349](https://github.com/amazing-fish/ghost_VPD/pull/349) + [PR #351](https://github.com/amazing-fish/ghost_VPD/pull/351) 已合入降级 VPD/充电站容器结构fail-closed校验 | 工作机复测非可用态拒止门禁 PASS 后关单 |
| [#345](https://github.com/amazing-fish/ghost_VPD/issues/345) | **已闭环（CLOSED）** | [PR #369](https://github.com/amazing-fish/ghost_VPD/pull/369)（[`d7f4be4d`](https://github.com/amazing-fish/ghost_VPD/commit/d7f4be4d435ba48ccbba039cca7b6d5cedbb5480)）已交付 `replay.version_diff` 诊断 | 已通过工作机单/多旧哈希可读性核验（[#345#issuecomment-7505780800](https://github.com/amazing-fish/ghost_VPD/issues/345#issuecomment-7505780800)）并关单 |
| [#352](https://github.com/amazing-fish/ghost_VPD/issues/352) | Track 3 低优待办 | — | 随 KC-3 解冻并入后续执行器清洁队列，保持单一目标 PR 约束 |
| [#355](https://github.com/amazing-fish/ghost_VPD/issues/355) | **已闭环（CLOSED）** | 已合 [#356](https://github.com/amazing-fish/ghost_VPD/pull/356)/[#357](https://github.com/amazing-fish/ghost_VPD/pull/357)/[#361](https://github.com/amazing-fish/ghost_VPD/pull/361)/[#362](https://github.com/amazing-fish/ghost_VPD/pull/362)/[#366](https://github.com/amazing-fish/ghost_VPD/pull/366)/[#367](https://github.com/amazing-fish/ghost_VPD/pull/367)/[#368](https://github.com/amazing-fish/ghost_VPD/pull/368)/[#369](https://github.com/amazing-fish/ghost_VPD/pull/369)/[#372](https://github.com/amazing-fish/ghost_VPD/pull/372)/[#373](https://github.com/amazing-fish/ghost_VPD/pull/373)/[#374](https://github.com/amazing-fish/ghost_VPD/pull/374)/[#375](https://github.com/amazing-fish/ghost_VPD/pull/375) + `10/23` 晋级 PR | `10/23` 正式入主干并解除 KC-3 冻结；新暴露根因已拆出至 [`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376) 与 [`#377`](https://github.com/amazing-fish/ghost_VPD/issues/377) |
| [#346](https://github.com/amazing-fish/ghost_VPD/issues/346) | Track 3 暂缓 | — | AA 树零命中的「亲友正在用车/停泊中」画面层卡片，与 `#347` 协同立项 |
| [#347](https://github.com/amazing-fish/ghost_VPD/issues/347) | Track 3 暂缓（平台能力增强） | — | 画面层 OCR 定位与验证能力；待 KC-5 收口后整体立项，严禁零散打补丁 |

### 3. 2026-12-07 晚间工作机实测验收增量（`#355` 冲刺 + `#371` 建单）

- **工作机 `main@9678be02` 实机进展（[#355#issuecomment-7483729334](https://github.com/amazing-fish/ghost_VPD/issues/355#issuecomment-7483729334)）**：`TC-QK-246`（`GATE-246-SPLIT` 经维护者授权按方案 A）与 `TC-QK-248`（`DEC-248`）均已真机通过并在工作机侧晋级 `regression`（工作机本地 `approved_regression` 由 `6/23` 升至 **`8/23`**，待同步本轮修复后提交合入）；同轮补采到 `TC-QK-247`（`DEC-247` 方案 A）列表与地图页两帧只读树，确认 `TC-QK-245` S11 锚点实机生效并定位到 `S_CITY_READY` 等待过严问题。`#344` 与 `#345` 因本轮未出现退化态与跨版本旧重放继续保持 `OPEN` 待再复现验关。
- **本轮纯零代码校准（`Δvpdtest_LOC = 0`）**：依据实测树完成 `TC-QK-247`（`DEC-247` 方案 A 列表直点进地图 + 动态园区归属）与 `TC-QK-245`（`S_CITY_READY` 兼容切城后结果行 `共 [1-9][0-9]* 个`，未修改 `K-QK-IDX-245/247`）纯 JSON 定标并保持 `approved`，使工作机在合入后可直冲 **`10/23`**。
- **新增开放 Issue [`#371`](https://github.com/amazing-fish/ghost_VPD/issues/371)（`P1-blocker`，已于 2026-12-08 验关 CLOSED）**：
  - [#371#comment-1](https://github.com/amazing-fish/ghost_VPD/issues/371#issuecomment-7484003382) **已按方案 1 解除阻断**：已在 [PR #372](https://github.com/amazing-fish/ghost_VPD/pull/372) 放开 `test_step1_hash_and_p1_blockers.py` 与 `test_workmachine_acceptance_fixes.py` 对 `candidate + 重放不足 blocked` 的真机进度兼容校验，并修复 `test_install_python.py` Windows `UTF-8` 解码；
  - **B6 / B7 / B3 引擎增强（已合入 [PR #373](https://github.com/amazing-fish/ghost_VPD/pull/373) 并关单）**：已于 [`c676621d`](https://github.com/amazing-fish/ghost_VPD/commit/c676621d3a7478cd422c4a0b4b85cc649c2c3996) 交付并通过工作机 3/3 真机冒烟关闭 `#371`。

### 4. 2026-12-08 `8/23 → 10/23` 主干落盘、Track 1.5 闭环与新暴露根因分流

- **`8/23` 入主干与 `#371`/`#345` 关单**：[PR #374](https://github.com/amazing-fish/ghost_VPD/pull/374)（[`05409db2`](https://github.com/amazing-fish/ghost_VPD/commit/05409db2e4fef39fdd0568bbf251a2bba7d5182c)）与 [PR #375](https://github.com/amazing-fish/ghost_VPD/pull/375)（[`21e19647`](https://github.com/amazing-fish/ghost_VPD/commit/21e19647d528fae2396578a344c47e26c200d266)）先后合入主干；`#371` 与 `#345` 经实机验关关闭。
- **`10/23` 正式入主干（Track 1.5 闭环 · KC-3 冻结解除）**：[PR #378](https://github.com/amazing-fish/ghost_VPD/pull/378)（[`1cce339f`](https://github.com/amazing-fish/ghost_VPD/commit/1cce339fbf1b212c88aa7030d111677f4fb5c421)）零引擎代码改动落盘 `TC-QK-245`（`c3b0544b21d8`）与 `TC-QK-247`（`4e0e77132483`），`approved_regression` 达成 **`10/23`**（`business_k89_map = 9/10` 全部已审 K89 清零），关闭 `#355` 与 `#340`。
- **第一性原理门禁拦截与 **DEC-230 方案 A** 落地**：云端拒收工作机侧删除 `within=qk_search_name_result_row` 与反填 `PR01` 的补丁后，按维护者批准的 **DEC-230 方案 A** 将 `TC-QK-230` 修订为 v6（仅核基线可读楼层 + 「路线」、严保同行约束、启用 `submit_enter`）并对齐 `K-QK-TC-059`，随即核销关单 `#335` 与 `#108`。
- **云端优先修复落盘与分级解冻同步**：
  - **[`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376)（[PR #379](https://github.com/amazing-fish/ghost_VPD/pull/379) → [`2c1168df`](https://github.com/amazing-fish/ghost_VPD/commit/2c1168df41305d0e5757547701ce24299fd649ad)）**：`locate.py` + `targets.json` + `vpd_nav.py` 完成重名同尾号车辆卡片 fail-closed 消歧，待实机冒烟验关（`status:code-ready-for-smoke`）。
  - **[`#377`](https://github.com/amazing-fish/ghost_VPD/issues/377)（[PR #380](https://github.com/amazing-fish/ghost_VPD/pull/380) → [`5d7ee7ed`](https://github.com/amazing-fish/ghost_VPD/commit/5d7ee7edfbceb3f902f97c5b36f3da4f3b3019ea)）**：注册 `qk_search_back`，`execute.py` 对 `vpd_ready` 默认启用 `ensure_home=True` 确定性退出搜索浮层，并交付 `input.submit_enter`，待实机冒烟验关（`status:code-ready-for-smoke`）。
  - **三层解冻盘点**：见 [`CONVERGENCE_GOVERNANCE.md` 第 6 节](CONVERGENCE_GOVERNANCE.md#6-三层解冻盘点与-cloud-first-协同闭环2026-12-08)。

### 5. 2026-12-09 工作机实测增量分析、PR #382（DEC-214/TC-QK-242）与 `#376/#344/#352` 收口

- **`TC-QK-230` v6 实机达标待落盘、`TC-QK-247` 已核销与 20 轮耗时基线（[`#355`](https://github.com/amazing-fish/ghost_VPD/issues/355) / [`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376)）**：
  - 工作机（`2SR0225303002019`）在 `21e19647`/`237e2508` 实测 `TC-QK-230` v6（`ec9d922e6fdb`）**`4/4 PASS`**，待导出 20 字段 replay 证据包回传云端后即可将主干 `approved_regression` 由 `10/23` 推进至 **`11/23`**；`TC-QK-247`（`4e0e77132483`）已在主干为 `regression`（[PR #378](https://github.com/amazing-fish/ghost_VPD/pull/378)），无需重复晋级 PR。
  - **20 轮耗时剖析**：`TC-QK-230` 总耗时 `95–109s`（`biz_steps 79.7–85.5s`、`cleanup 11.7–12.6s`、`cap_setup` 热态 `2.2–2.6s` vs 冷启动 `9.8–14.6s`、`dsp_p50 359–532ms`、`obs_n 2–41`）。
- **[PR #382](https://github.com/amazing-fish/ghost_VPD/pull/382)（[`66d871b3`](https://github.com/amazing-fish/ghost_VPD/commit/66d871b300f21309e0243d6f0db86a988c4388a5)）已合入**：
  - 确认 **DEC-214**（`K-QK-014` 沿途找车位归属算路策略、`K-QK-006` 唤醒车辆无需授权）与 `TC-QK-214` 对齐；
  - 完成 **`TC-QK-242` v7 全参数化**（园区/车位/POI/VIN + `target_params` + `flows.json` + POI/XPath 注入校验）；
  - 修复**缺陷 5**：`runtime_data.py` 与 `execute.py` 对未绑定 `${var:...}` / `${...}` 模板执行 fail-closed 拦截。
- **[PR #383](https://github.com/amazing-fish/ghost_VPD/pull/383)（[`8a18df6c`](https://github.com/amazing-fish/ghost_VPD/commit/8a18df6ca72048ed94b870f507183044e403296e)）导航加固与状态对齐**：
  - **[`#352`](https://github.com/amazing-fish/ghost_VPD/issues/352)（已自动关单 CLOSED）**：`_has_loading_marker(tree)` 统一检查 visible `text` 与 `description`，彻底消除纯 `description` 加载控件误判。
  - **[`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376)（`status:code-ready-for-smoke`，待实机复验关单）**：在 [PR #379](https://github.com/amazing-fish/ghost_VPD/pull/379) 基础上补齐缺陷 3：`touch_target` 接收容器多 VIN 拦截（0 次 tap 直出 `ambiguous`）及同名车型（如两辆「问界 F3」）重开列表 VIN 顶部回读与退回轮询核验。
  - **[`#344`](https://github.com/amazing-fish/ghost_VPD/issues/344)（已标 `status:code-ready-for-smoke`，待实机复验关单）**：在 `states.json` `qk_vpd_home` 禁配 `扫码充电`/`即插即充`/`加载中`，并对 `park_name=None` 首页启用 `_check_vpd` 连续两帧确认，阻断缺陷 1/2 充电退化卡瞬态误过。
- **`TC-QK-230` v6 晋级 `regression`（`11/23` 达标，零引擎代码改动）与全量单测基线同步**：
  - 接收工作机在 [`#355`](https://github.com/amazing-fish/ghost_VPD/issues/355) 回传的 4 轮 20 字段真机 `replay` 记录（`ec9d922e6fdb` / `3ab164dab305`），通过 `vpdtest case promote` 晋级 `TC-QK-230` 至 `regression`，主干 `approved_regression` 推进至 **`11/23`**（`business_vpd_core = 2/13`，`business_k89_map = 9/10`），同步修复 `test_k89_case_display_evidence.py` 与 `test_p0_role_accounting.py` 两处全量基线陈旧断言。

### 6. 2026-12-09 Wave 0 云端闭环与 v0.4 范围重排

- **Wave 0 云端双 PR 落地**：[PR #385](https://github.com/amazing-fish/ghost_VPD/pull/385)（[`c87bc749`](https://github.com/amazing-fish/ghost_VPD/commit/c87bc749b065d24053be6021cc1e3f00941687bb)）与 [PR #386](https://github.com/amazing-fish/ghost_VPD/pull/386)（[`d44443d2`](https://github.com/amazing-fish/ghost_VPD/commit/d44443d22fe432ed6fd93ab1a4d63162f318f1cc)）已全量合入，交付测试开始自动息屏保活（默认 15 min > 10 min）、回归（`run`/`suite`）与探索（`explore`/`session`）四态结论截图依据（`verdict_evidence`）、`report.md` + 单文件离线 `report.html` 双产出与轻量 `metrics` 埋点。
- **陈旧单核销与队列重排（v0.4 方案 A）**：
  - **[`#326`](https://github.com/amazing-fish/ghost_VPD/issues/326)（核销关单）**：所列 P0/P1/P2 项均已修复或拆入独立子单，模块 B 双 APP 登录已验关，且「设备反复熄屏」已由 Wave 0 `keep_awake`（>10min）能力闭环。
  - **[`#111`](https://github.com/amazing-fish/ghost_VPD/issues/111)（保留追踪剩余验收项）**：同轮读回收藏搜索已在 `TC-QK-230` v6 + `TC-QK-230-SPOT-NAME` 达成双 `regression`，余留跨第二园区/空收藏 `not_applicable` 泛化验证，随 Wave 1/2 择机收口。
  - **[`#247`](https://github.com/amazing-fish/ghost_VPD/issues/247) / [`#332`](https://github.com/amazing-fish/ghost_VPD/issues/332) / [`#333`](https://github.com/amazing-fish/ghost_VPD/issues/333)（转入 v0.5，不阻塞 v0.4）**：按维护者批准方案 A，v0.4 主打乾崑 APP 完整闭环，鸿蒙智行保持 `TC-MOTOR-HM-002` 基础冒烟。
  - **Wave 0 工作机待收口验关**：[`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376) / [`#344`](https://github.com/amazing-fish/ghost_VPD/issues/344) / [`#377`](https://github.com/amazing-fish/ghost_VPD/issues/377) + `TC-QK-242` v7 首跑（顺手清零 [`#135`](https://github.com/amazing-fish/ghost_VPD/issues/135)）+ 真机核查 Wave 0 双态报告与 >10min 息屏保活。

### 7. 2026-12-10 Wave 0 三项关键决策确认与 Wave 1 建档待实机

- **Wave 0 三项决策确认落盘**：
  - `W0-DEC-1`：确认保持测试结束后默认不自动恢复熄屏时间（规避 `#136` HarmonyOS `power-shell timeout -r` 失败），并将亮屏解锁态自动保活（`>10min`）补齐至交互单步命令 `observe` / `act`。
  - `W0-DEC-2`：[`#343`](https://github.com/amazing-fish/ghost_VPD/issues/343)（启境等 Image 型车名）明确列为 **v0.4 已知限制、排入 v0.5**；[`#64`](https://github.com/amazing-fish/ghost_VPD/issues/64)（未登录冷启验关）不阻塞 v0.4 发版。
  - `W0-DEC-3`：`SKILL.md` 版本号待 Wave 1 真机收口切 v0.4 tag 时统一升版；离线 HTML 维持原图内联保真。
- **Wave 1 (`B1` 10 行) 云端建档就绪、待实机执行后再签字晋级**：[PR #388](https://github.com/amazing-fish/ghost_VPD/pull/388)（[`1d95d97d`](https://github.com/amazing-fish/ghost_VPD/commit/1d95d97d7fac25127929775382de45678cc352ec)）已合入 `TC-QK-250~258` + `TC-QK-242` 套件与 8 条 `unconfirmed` 候选判据（关联 [`#136`](https://github.com/amazing-fish/ghost_VPD/issues/136)），按维护者「其他先等实机执行」指示暂不预签判据或预晋级。

### 8. 2026-12-22 主干增量对账（锚定 `main @ b67ddb1`，PR `#389` + `#391–#396`）

- **最新主干基线与关键指标**：
  - **HEAD**：[`b67ddb1`](https://github.com/amazing-fish/ghost_VPD/commit/b67ddb1919b90f027843ee3eba69b2701588f26e)（合入 [PR #389](https://github.com/amazing-fish/ghost_VPD/pull/389) `observe/act` 保活、[PR #391](https://github.com/amazing-fish/ghost_VPD/pull/391) 安全与证据完整性加固、[PR #392](https://github.com/amazing-fish/ghost_VPD/pull/392) D4 套件分级熔断、[PR #393](https://github.com/amazing-fish/ghost_VPD/pull/393) `PR-W1` `report_model.py` 单源 MD/HTML 同构、[PR #394](https://github.com/amazing-fish/ghost_VPD/pull/394) `PR-W2` Console 只读工作台、[PR #395](https://github.com/amazing-fish/ghost_VPD/pull/395) `motor_hm` `module:ability` 启动拆分与展开态 `obs-0009` `qk_car_select`、[PR #396](https://github.com/amazing-fish/ghost_VPD/pull/396) 全量 CI 回归修复/HDC 与 Console 加固/损坏观测回退保留/纯 Image `_confirm_car` VIN 重验）。
  - **资产与覆盖盘点**：全库 **52 条用例**（`13` `regression`、`30` `draft`、`9` `exploration_record`）；业务回归 **`11/32`**（`business_k89_map = 9/10`、`business_vpd_core = 2/22`）+ `framework_smoke = 2/10`；`capability_adopted = 12/52`；十月 OneBox 基线 **150 行**。
  - **结构熵棘轮（`audit_entropy.py --check-ratchet`）**：`engine=55 files / 25821 LOC | SCCs=0 (0 modules) | deferred_internal=43 (all=80) | app_literals=20 | screen_literals=0 | cap_adopted=12/52 | dead_configs=0`（全部通过）。
  - **开放 Issue 总量**：**22 条开放**，其中 **5 条活跃 v0.4 验收/阻断主单**（[`#390`](https://github.com/amazing-fish/ghost_VPD/issues/390) 验收总单、[`#343`](https://github.com/amazing-fish/ghost_VPD/issues/343)、[`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376)、[`#377`](https://github.com/amazing-fish/ghost_VPD/issues/377)、[`#344`](https://github.com/amazing-fish/ghost_VPD/issues/344)）；[`#254`](https://github.com/amazing-fish/ghost_VPD/issues/254)（WeLink 通知）继续**冻结**，后续归属独立 `welink-local-agent-bridge`。平台路线明确为 **Harmony 优先 → iOS / Android**。
- **工作机最新真机回执（基于 `3b30904`，`SGT-AL10 / OpenHarmony-7.0.0.130`，`qiankun_hm 2.0.4.100`，`motor_hm 3.0.4.241`）**：
  - `TC-HM-S01`（PR `#395` `10104001` 启动修复）与 `TC-MOTOR-HM-002` 全流程步骤通过，当前 `pending` 仅因 `K-MOT-001/002` `applies_to` 锁定 `3.0.3.200`（待维护者裁定是否沿 `#335` 先例解除版本锁定）；
  - K89 文本车名 9/9 在 R2 全通；PR `#394` Console 工作台本机回环联调通过（`snapshot_display` 兜底，`/api/handoffs` 嵌套解析已于 PR `#396` 修复）；
  - `#390/#343/#376/#377/#344` 保持 OPEN：尚缺折叠屏 `HOP-AL00` 纯 Image 路径真机复验、`TC-QK-230`（4 项基线实机参数）与 `#344` 充电退化卡复验。

### 9. 2026-12-23 `v0.4.0` 正式切版收口与诚实核验边界（锚定 `main @ 3c8512c`，PR `#398–#400`）

- **本批收口合入**：
  - [PR #398](https://github.com/amazing-fish/ghost_VPD/pull/398)（[`4c8e488`](https://github.com/amazing-fish/ghost_VPD/commit/4c8e4883819d1196adcb7ba1cbf882e67eb4585f)）：`A1` 已确认知识规则解除过严版本锁（`K-MOT-001/002` 不再锁定 `3.0.3.200`）、`B1` 运行期经验候选隔离至 `runs/.experience-candidates/`、`E3-3` `unlock --status`/`--clear-guard`、`E3-4`；
  - [PR #399](https://github.com/amazing-fish/ghost_VPD/pull/399)（[`5664cbe`](https://github.com/amazing-fish/ghost_VPD/commit/5664cbe41a5587d9e085a45d319bbe3246a9b13c)）：`E1`/`E1b` `suite --data KEY=VAL` 异构路由与车架号无关套件 `v04_qiankun_regression`、`E2` 声明式不支持停车场 `environment_block`、`E3-2` D4 熔断与完整 64 位可领取 `event_id` 报告摘要；
  - [PR #400](https://github.com/amazing-fish/ghost_VPD/pull/400)（[`3c8512c`](https://github.com/amazing-fish/ghost_VPD/commit/3c8512c995c90368a11a56e41a6592a46a26be25)）：修复工作机 [`#390`](https://github.com/amazing-fish/ghost_VPD/issues/390) c10 暴露的原子能力 `/api/handoffs` `source_missing=true`（`events.jsonl` 符号链接安全 4 MiB 有界回退 + `capability_end` 非敏感 `reason`）与未登录 `login_block_texts` / `_ensure_car_tab` `out_of_app` 盲退及前台查询失败区分。
- **实测与离线门禁分层对账（严禁虚构结论）**：
  - **Real-Device Verified**：SGT-AL10 K89 `9/9` + `switch-vehicle` + `TC-QK-230` v6 `4/4`（`11/32` 正式业务回归）；`HOP-AL00`（`#390` c10 @ `5664cbe`）D4 `case_isolated`/`deferred_handovers`、`B1` 零脏树、`E1`/`E1b` 单命令套件顺序与异构 `--data` 路由、`E3-2` MD/HTML 64 位 `event_id` 摘要、`E3-3` 只读 `unlock --status`（`status=clear, exists=false`）及 Console `keep_awake`（`900000ms` 覆盖与退出恢复 `600000ms`）（本机 `motor_hm` 为未登录 `3.0.3.200`，跨版本 `3.0.4.241` 真机签收留待 v0.5）。
  - **Offline CI Verified**：`audit_entropy.py --check-ratchet` **PASS**（`engine=55 files / 26430 LOC | SCCs=0 | deferred_internal=43 | app_literals=20 | screen_literals=0 | cap_adopted=12/52 | dead_configs=0`）；`case readiness` `52/52 present`（`analysis_errors=0`、`inspection_errors=0`）；Tier-0 快速门禁 **297 passed**；全库 3 分片离线 `pytest`（全部 **221** 个测试文件）**5,114 passed, 23 skipped, 0 failed**，完整覆盖 `A1` 跨版本规则解锁（`K-MOT-001/002`、`K-QK-004`）、`E2`、`E3-3`（`--status`/`--clear-guard`）与 PR `#400`。
  - **Known Limitations Carried to `v0.5`**（开放 Issue 仍为 **22 条**，不跨边界假关单）：[`#343`](https://github.com/amazing-fish/ghost_VPD/issues/343)/[`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376) 纯 Image 车名任意真机样本核销（不绑定折叠屏）、[`#377`](https://github.com/amazing-fish/ghost_VPD/issues/377)/[`#344`](https://github.com/amazing-fish/ghost_VPD/issues/344) 真机冒烟与 `E2` 现场不支持停车场实测、`HOP-AL00` 展开态登录面板 `Scroll` 裁切（`visible_fraction ≈ 0.295`）、`motor_hm` 未登录态 `settings` / `3.0.4.241` 已登录冒烟与登录能力（[`#247`](https://github.com/amazing-fish/ghost_VPD/issues/247)/[`#332`](https://github.com/amazing-fish/ghost_VPD/issues/332)/[`#333`](https://github.com/amazing-fish/ghost_VPD/issues/333)）、`TC-QK-242` v7 & Wave 1 `B1` 晋级、OCR [`#347`](https://github.com/amazing-fish/ghost_VPD/issues/347) 及精简 `PR-W3`（仅 Console handoff claim/resolve + 队列提示条）；[`#254`](https://github.com/amazing-fish/ghost_VPD/issues/254)（WeLink）继续冻结并归属独立 `welink-local-agent-bridge`。

### 10. 2026-12-26 `v0.4.6`（Stage A）与 `v0.5.0` 里程碑梳理

- **已闭环核销**：
  - [`#420`](https://github.com/amazing-fish/ghost_VPD/issues/420)（精简 `PR-W3` Console 鉴权人工交接 `claim`/`resolve` 与队列提示条）：已在 PR `#405`（`95da878`）合入并经回环实测核销关闭。
  - [`#419`](https://github.com/amazing-fish/ghost_VPD/issues/419)（精简重构本地执行报告信息密度与结构层次）：由 `v0.4.6` Stage A PR 随 `Closes #419` 收口。
- **新建 `v0.5.0` 主线单**：
  - [`#425`](https://github.com/amazing-fish/ghost_VPD/issues/425)（`P0`）：Stage B 控制台「任务确认卡 + 受控启动/停止」自然语言执行闭环；
  - [`#426`](https://github.com/amazing-fish/ghost_VPD/issues/426)（`P1`）：`v0.4.5` 真机 `5MT0225B05000904` 暴露的 `TC-QK-230` 重名收藏搜索结果行消歧与探索/`user_data` 护栏闭环。
- **`v0.4.5` 真机回执留档（`5MT0225B05000904` / `qiankun_hm 2.0.5.300` / `suite-20261226-105453-a7b2`）**：`keep_awake` 退出后 `0.282s` 自动恢复（无 `OverrideTimeout` 残留）；`report.html` 降至 `546,007 B`（`0.521 MiB`，8 引用对应 4 份去重 JPEG 载荷）；顶层 `runs/run-*` 零新增；`wp1` 稳定报 `failed / product`（`K-QK-FAV-001`），`wp2` 成功打开含「编辑」面板后因双路点同名「1号停车点」报 `pending / tool`（已转入 `#426`）。


