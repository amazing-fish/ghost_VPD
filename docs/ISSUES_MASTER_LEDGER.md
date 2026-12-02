# ghost_VPD Issues 全量重整总台账（替代旧伞状单 #65 / #80）

> 更新基线：`main` @ [`7b79cc17`](https://github.com/amazing-fish/ghost_VPD/commit/7b79cc17490ce6adc3bed025cc55e5794e9d1d41) → `fix/l4-breakthrough-335-336-and-login-unattended-332-333`（L4 `replay_verified` 破零攻坚 `#335/#336` + 登录无人值守闭环 `#332/#333`）
> 治理原则：单一问题单一边界、实机复验 PASS 即关单、废除长评论伞状跟踪单，所有活跃任务按 **P1 阻塞攻坚 / P1-P2 人工裁定 / P2 混合渲染与手势 / P3 外部协同** 四队列纳管。

## 一、重整前后盘点摘要

| 维度 | 重整前状态 | 当前状态（`main@7b79cc17` 验收后） | 核心变化 |
| --- | --- | --- | --- |
| 未关闭 Issues 总数 | 26 个（25 个无标签） | **15 个**（新增工作机实机阻塞单 `#332/#333/#335/#336` 已全量修复待合入） | 已实机 PASS 关停 `#321/#322/#324/#325/#328/#329/#330` 与非缺陷单 `#334` |
| 资产 `stale` 过期审核数 | 9 条（`TC-QK-240..249`） | **0 条** | `K-QK-IDX-240..249` 同步去掉 `app_version` 硬编码（`#335`），`TC-QK-240` 与 `TC-QK-230-SPOT-NAME` 均解除 L4 晋级阻断 |
| 可直接晋级资产（`eligible`） | 4 条 | **13 条**（`analysis_errors=0 / inspection_errors=0 / stale=0`，含 9 条 `business_k89_map` `approved` 待晋级 + `TC-QK-230-SPOT-NAME` `candidate`） | 破除 `#335/#336` 后，工作机两轮重放即可驱动 L4 `replay_verified` 从 `0/23` 破零 |
| `vehicle_fault` 静态阻断用例 | 5 条（`101/214/216/219/227`） | **0 条（静态阻断已清零）** | `qiankun_hm` UI 级 `vehicle_fault` 条件提供者已落地（待故障态再验瞬态横幅） |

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
| [#334](https://github.com/amazing-fish/ghost_VPD/issues/334) | `qiankun_hm` 协议勾选与登录结果误判（非产品缺陷） | **非缺陷关单（3 项加固已吸收）** | 确认为非产品 bug；3 项执行器加固（`check_protocol` 后置复核、`qk_login_btn` 精确 `Button`、自动消解「用户协议和隐私条款」）并入本轮 PR |
| [#257](https://github.com/amazing-fish/ghost_VPD/issues/257) / [#288](https://github.com/amazing-fish/ghost_VPD/issues/288) / [#308](https://github.com/amazing-fish/ghost_VPD/issues/308) / [#309](https://github.com/amazing-fish/ghost_VPD/issues/309) / [#316](https://github.com/amazing-fish/ghost_VPD/issues/316) / [#237](https://github.com/amazing-fish/ghost_VPD/issues/237) / [#45](https://github.com/amazing-fish/ghost_VPD/issues/45) / [#118](https://github.com/amazing-fish/ghost_VPD/issues/118) / [#65](https://github.com/amazing-fish/ghost_VPD/issues/65) / [#80](https://github.com/amazing-fish/ghost_VPD/issues/80) | Step 1 早期治理、跨屏/版本适配与退役伞状单 | **已归档关单** | 详见历次 PR（#286/#290/#292/#294/#306/#313/#315/#318/#319）与本台账队列拆解 |

## 三、保留活跃队列（15 个，按优先级与标签严格分流）

### 队列 A：P1 阻塞攻坚（本轮 PR 全量破除 4 项新阻塞 `#335/#336/#332/#333`）

| Issue | 标准化标签 | 代码交付与验收闭环状态 | 下一步工作机验收闭环动作 |
| --- | --- | --- | --- |
| [#335](https://github.com/amazing-fish/ghost_VPD/issues/335) / [#135](https://github.com/amazing-fish/ghost_VPD/issues/135) | `P1-blocker`, `area:asset-corpus`, `status:code-ready-for-smoke` | **已按所有者裁定根治**（version 不重要，保留两类样式 `style_a/style_b`）：移除 `K-QK-IDX-240..249` `applies_to.app_version` 硬编码并登记样式分层 | 合入后复跑 `TC-QK-240`（`--data vin_tail=002685`）2 次重放，实机验证 `A1=pass` 并晋级 `replay_verified`（关 `#335`） |
| [#336](https://github.com/amazing-fish/ghost_VPD/issues/336) / [#111](https://github.com/amazing-fish/ghost_VPD/issues/111) | `P1-blocker`, `area:qiankun_hm`, `status:code-ready-for-smoke` | **已按所有者裁定根治**：`readrefs` 新增 `absent_pattern` 语义 + `verdict` 新增 `optional_if_read_absent` 降级 `not_applicable`（同时顺手修复 `R_FLOOR="L1层"` 拼出 `"L1层层"` 隐藏缺陷） | 合入后复跑 `TC-QK-230-SPOT-NAME` 2 次重放，验证无号车位 `L1层-车位` `passed` 且带号车位仍严格全检（关 `#336`） |
| [#332](https://github.com/amazing-fish/ghost_VPD/issues/332) / [#333](https://github.com/amazing-fish/ghost_VPD/issues/333) / [#326](https://github.com/amazing-fish/ghost_VPD/issues/326) / [#247](https://github.com/amazing-fish/ghost_VPD/issues/247) | `P1-blocker`, `area:motor_hm`, `status:code-ready-for-smoke` | **已从第一性原理打通系统窗遮罩探测与无人值守闭环**：`unobservable` 自动走 `sysdialog.diagnose_cover`（华为账号 `SCBSysDialogDefault` 挑战 1–3s 即报 `action_required=True`；`location_permission_dialog` / `motor_privacy_update` / `qk_privacy_terms_dialog` 经审阅自动消解；`unlock_actions/capability_actions` 恒定落盘） | 合入后复测 `motor_hm` 冷启动/顶号后全无人值守 `logged_in` + 系统挑战即时交接通知，验收后成组关单 `#332/#333/#326/#247` |
| [#56](https://github.com/amazing-fish/ghost_VPD/issues/56) | `P1-blocker`, `area:qiankun_hm`, `status:code-ready-for-smoke` | **实机核对 2/3 命中**（`qk_vpd_vehicle_scope`、`qk_vpd_start_ready`）；`qk_vpd_fault_banner` 已补外层浮层兜底 | 故障场景下结合 `--capture-transient` 校准，并推进剩余 `vehicle_in_vpd_map` 条件提供者 |
| [#64](https://github.com/amazing-fish/ghost_VPD/issues/64) | `P1-blocker`, `area:qiankun_hm`, `status:code-ready-for-smoke` | 本轮一并补齐 `check_protocol` 后置复核、`qk_login_btn` 精确 `Button` 与「用户协议和隐私条款」自动消解（原 `#334` 3 项加固） | `qiankun_hm` 真机完整冷启动登录签收后关单 |

### 队列 B：P1/P2 人工判据与产品口径裁定（3 个 —— `status:needs-human-ruling`）

| Issue | 标准化标签 | 需人工/产品拍板的最小决策点 |
| --- | --- | --- |
| [#136](https://github.com/amazing-fish/ghost_VPD/issues/136) | `P1-blocker`, `area:asset-corpus`, `status:needs-human-ruling` | 批量审阅 `C13–C28` 共 16 条候选业务判据（通过即解锁剩余 24 行语料资产化） |
| [#108](https://github.com/amazing-fish/ghost_VPD/issues/108) | `P2-product-ruling`, `area:qiankun_hm`, `status:needs-human-ruling` | 裁定金桥园区路点结果行「下车点 L1层」无编号属产品设计（可选字段）还是缺陷 |
| [#109](https://github.com/amazing-fish/ghost_VPD/issues/109) | `P2-product-ruling`, `area:qiankun_hm`, `status:needs-human-ruling` | 跟踪产品侧 VPD 空搜索结果整块空白无「未找到」提示缺陷（注册 `known_failure` 缺陷单号） |

### 队列 C：Step 2 混合渲染表面与高阶手势积压（5 个 —— `P2-hybrid-gesture`）

| Issue | 标准化标签 | Step 2 架构演进解法 |
| --- | --- | --- |
| [#54](https://github.com/amazing-fish/ghost_VPD/issues/54) | `P2-hybrid-gesture`, `area:policy-review` | 引入受控视觉锚点通道（`reviewed_visual_anchors`：限定归一化 ROI + 模板/OCR 双重核验），破除 AVM 影像俯视按钮死锁 |
| [#142](https://github.com/amazing-fish/ghost_VPD/issues/142) | `P2-hybrid-gesture`, `area:qiankun_hm` | 引入有界区域 OCR 只读断言（`visual_text_present`），验证 AA 树不可见的自绘 Toast「最多可收藏5个车位」 |
| [#82](https://github.com/amazing-fish/ghost_VPD/issues/82) | `P2-hybrid-gesture`, `area:qiankun_hm` | 折叠屏 `Swiper` 947 vs 1264 右缘裁剪自动横滑入视口后再点击 |
| [#134](https://github.com/amazing-fish/ghost_VPD/issues/134) | `P2-hybrid-gesture`, `area:qiankun_hm` | `HdcDevice` 接入 `/bin/uinput -T` 双指缩放（`pinch`）原语 |
| [#58](https://github.com/amazing-fish/ghost_VPD/issues/58) | `P2-hybrid-gesture`, `area:qiankun_hm` | 地图/3D 表面相对拖动实机校准与防误触边界确认 |

### 队列 D：P3 外部通知协同（1 个 —— `P3-ops-tooling`）

| Issue | 标准化标签 | 定位 |
| --- | --- | --- |
| [#254](https://github.com/amazing-fish/ghost_VPD/issues/254) | `P3-ops-tooling` | 在 Runner 外层增加可选 Webhook Hook：当 `action_required=true`（安全码/短信/监护确认）时触发 WeLink 提醒，不侵入核心包 |
