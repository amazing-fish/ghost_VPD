# ghost_VPD Issues 全量重整总台账（替代旧伞状单 #65 / #80）

> 更新基线：`main` @ [`0ed5098`](https://github.com/amazing-fish/ghost_VPD/commit/0ed50987cad10603c2f79b062a9a8ad0f12a3fd7) → `feat/step1-hash-purge-and-p1-blockers`（Step 1 演进补丁集）
> 治理原则：单一问题单一边界、代码合入即关单、废除长评论伞状跟踪单，所有活跃任务按 **P1 阻塞攻坚 / P1-P2 人工裁定 / P2 混合渲染与手势 / P3 外部协同** 四队列纳管。

## 一、重整前后盘点摘要

| 维度 | 重整前状态 | 重整后状态 | 核心变化 |
| --- | --- | --- | --- |
| 未关闭 Issues 总数 | 26 个（25 个无标签） | **16 个**（100% 标准化标签） | 立即关停 10 个已解决僵尸单与重复伞状单 |
| 资产 `stale` 过期审核数 | 9 条（`TC-QK-240..249`） | **0 条** | 激进删除多维哈希连坐与 `review_snapshot.py`，9 条直通 `approved` |
| 可直接晋级资产（`eligible`） | 4 条 | **13 条** | K89 地图列表 9 条 + 核心 4 条全部解除晋级阻塞 |
| `vehicle_fault` 静态阻断用例 | 5 条（`101/214/216/219/227`） | **0 条（静态阻断已清零）** | 新增 `qiankun_hm` UI 级 `vehicle_fault` 条件提供者 |

## 二、立即关单清单（10 个：已合入僵尸单 + Step 1 根治单 + 退役伞状单）

| Issue | 原标题摘要 | 关单分类 | 核验依据 / 承接去向 |
| --- | --- | --- | --- |
| [#257](https://github.com/amazing-fish/ghost_VPD/issues/257) | `TC-QK` 资产 `device_form/app_version` 写死 `bar` | 已合入未关单 | 已由 [PR #286](https://github.com/amazing-fish/ghost_VPD/pull/286)、[#290](https://github.com/amazing-fish/ghost_VPD/pull/290)、[#292](https://github.com/amazing-fish/ghost_VPD/pull/292)、[#294](https://github.com/amazing-fish/ghost_VPD/pull/294) 彻底移除并完成折叠屏实机复验 |
| [#288](https://github.com/amazing-fish/ghost_VPD/issues/288) | 名称结果行目标 `2.0.4.106` 结构适配 | 已合入未关单 | `qk_search_name_result_row` 双分支已在 [#308](https://github.com/amazing-fish/ghost_VPD/issues/308) 实机验证命中；非横幅 `qk_vpd_home` 已由 [PR #306](https://github.com/amazing-fish/ghost_VPD/pull/306) 合入 |
| [#308](https://github.com/amazing-fish/ghost_VPD/issues/308) | `TC-QK-230-SPOT-NAME @ 2.0.4.106` 身份口径裁定 | 已合入未关单 | 同行身份绑定与判据扩围已由 [PR #313](https://github.com/amazing-fish/ghost_VPD/pull/313) 与 [PR #315](https://github.com/amazing-fish/ghost_VPD/pull/315) 合入 |
| [#309](https://github.com/amazing-fish/ghost_VPD/issues/309) | 工作机 GitHub HTTPS 407 TLS 证书库配置 | 环境单已闭环 | `http.sslBackend=schannel` + `schannelCheckRevoke=false` 已在工作机生效并固化知识文档 |
| [#316](https://github.com/amazing-fish/ghost_VPD/issues/316) | `240/244` 园区名写死与宽屏双 Grid 定位歧义 | 已合入未关单 | 已由 [PR #318](https://github.com/amazing-fish/ghost_VPD/pull/318) 与 [PR #319](https://github.com/amazing-fish/ghost_VPD/pull/319) 合入解决 |
| [#237](https://github.com/amazing-fish/ghost_VPD/issues/237) | 去掉 `validation-device-*` 假脱敏设备别名 | Step 1 已根治 | Step 1 Commit 2 已将 `TC-HM-S01` 与 `TC-MOTOR-HM-002` 恢复为真实序列号 `hdc:5MT0225B05000904` |
| [#45](https://github.com/amazing-fish/ghost_VPD/issues/45) | 工程治理：知识元数据、测试隔离与审计 | Step 1 已根治 | Step 1 已清理 `engine_snapshot` 膨胀、修复 `TC-MOTOR-HM-004/005` 悬空引用并落地 `run_local_ci.py --fast` 秒级门禁 |
| [#118](https://github.com/amazing-fish/ghost_VPD/issues/118) | 车位搜索 `session-s293` 现场证据与复验 | 重复跟踪单合并 | 搜索执行缺陷由 [#322](https://github.com/amazing-fish/ghost_VPD/issues/322) 修复，跨园区 2 次真机晋级统一归口至 [#111](https://github.com/amazing-fish/ghost_VPD/issues/111) |
| [#65](https://github.com/amazing-fish/ghost_VPD/issues/65) | 资产交付与逐例验收（49 条评论历史总单） | 伞状单退役 | 由本台账承接全局视图；剩余子项分别归口至 [#135](https://github.com/amazing-fish/ghost_VPD/issues/135)、[#111](https://github.com/amazing-fish/ghost_VPD/issues/111)、[#56](https://github.com/amazing-fish/ghost_VPD/issues/56) |
| [#80](https://github.com/amazing-fish/ghost_VPD/issues/80) | 搜索资产验收总单 | 伞状单退役 | 拆解归口至 [#322](https://github.com/amazing-fish/ghost_VPD/issues/322)（执行器）、[#111](https://github.com/amazing-fish/ghost_VPD/issues/111)（晋级）、[#108](https://github.com/amazing-fish/ghost_VPD/issues/108)/[#109](https://github.com/amazing-fish/ghost_VPD/issues/109)（产品口径） |

## 三、保留活跃队列（16 个：按优先级与标签严格分流）

### 队列 A：P1 阻塞攻坚（含工作机验收新开单 #324 / #325 / #326）

| Issue | 标准化标签 | 代码交付与验收闭环状态 | 下一步工作机验收闭环动作 |
| --- | --- | --- | --- |
| [#326](https://github.com/amazing-fish/ghost_VPD/issues/326) / [#325](https://github.com/amazing-fish/ghost_VPD/issues/325) / [#247](https://github.com/amazing-fish/ghost_VPD/issues/247) | `P1-blocker`, `area:motor_hm`, `status:code-ready-for-smoke` | **登录能力全链路根治就绪**：修复 `motor_hm` ability=`XCarApp:EntryAbility`；统一 `resolve_secret_value` 解析标量与 `{"value": "..."}` 形态并保护脱敏；惰性校验凭据实现已登录态（含弹窗/落地页后）零凭据读取；补齐 `fx_tab/jx_tab/gc_tab/fw_tab` 切「我的」与华为账号 `account_select` 分类、`motor_account_select_other` / `motor_account_input` / `motor_pwd_input`（精确 `textField[@hint=...]`）；新增 `SheetWrapper` 受控单次 `back` 恢复与条件化 `dismiss_ime`（防误关 Sheet） | 在工作机 `5MT0225B05000904` 实机跑通 `vpdtest login --app motor_hm --authorize account_state` 未登录完整漏斗与顶号确认分支 |
| [#321](https://github.com/amazing-fish/ghost_VPD/issues/321) | `P1-blocker`, `area:policy-review`, `status:code-ready-for-smoke` | **策略解耦已真机通过，XPath 补修已合入**：修正 `qk_default_spot` 并集优先级 `(…)[1]` 并排除含「停车点」默认徽标卡片（工作机实测 `status=planned` 未点开始） | 合入后复验窄屏/宽屏 `start-plan --mode default_spot` 即可关单 |
| [#322](https://github.com/amazing-fish/ghost_VPD/issues/322) | `P1-blocker`, `area:qiankun_hm`, `status:code-ready-for-smoke` | **工作机三条验收点全部通过（可关单）**；额外在 `CapabilityRuntime.finish()` 拆分上报 `unlock_actions` 与 `capability_actions`，消除锁屏动作对 0 动作口径的干扰 | 确认关单 [#322](https://github.com/amazing-fish/ghost_VPD/issues/322) |
| [#324](https://github.com/amazing-fish/ghost_VPD/issues/324) | 验收总记录 | 已落地分应用「暂无可用打开方式」弹窗治理（`qiankun_hm` benign 点「知道了」/`motor_hm` anomaly 阻断，同时覆盖应用内 `states.json` 与整屏 `system_dialogs.json`） | 合入后复跑工作机验收清单并关闭已完成子单 |
| [#135](https://github.com/amazing-fish/ghost_VPD/issues/135) | `P1-blocker`, `area:asset-corpus`, `status:code-ready-for-smoke` | **9 条已晋级 `candidate`，解除 `000228` 硬编码**：`runtime_data` 扩展受控字母数字 `vin_tail` 槽位，`TC-QK-240..249` 全部改为 `--data vin_tail=<尾号>` 参数化且保持 `review=approved / eligible` | 在工作机用当前在线车执行 `vpdtest run TC-QK-24x --data vin_tail=<尾号> --authorize vehicle_selection --record-replay` 完成 2 次重放冲刺 `replay_verified` |
| [#56](https://github.com/amazing-fish/ghost_VPD/issues/56) | `P1-blocker`, `area:qiankun_hm`, `status:code-ready-for-smoke` | **实机核对 2/3 命中**：`obs-0004` 为车辆就绪态（`fault_banner=not_found` + `start_ready=found` → 正确判 `vehicle_fault=False`）；已为 `qk_vpd_fault_banner` 补齐 `VPD_HOME_VIEW` 外层兄弟浮层兜底策略，纯画面层瞬态故障保持 fail-closed `unknown` | 故障场景下结合 `--capture-transient` 校准，并推进剩余 `vehicle_in_vpd_map` 条件提供者 |
| [#64](https://github.com/amazing-fish/ghost_VPD/issues/64) | `P1-blocker`, `area:qiankun_hm`, `status:code-ready-for-smoke` | `<=10s` 原子登录、双 `SelectOverlay`、条件化 `dismiss_ime` 与 `SheetWrapper` 恢复已齐备 | 范围收敛为 `qk_protocol_unchecked` 后置核验与 `login_provenance` 真机签收后关单 |
| [#111](https://github.com/amazing-fish/ghost_VPD/issues/111) | `P1-blocker`, `area:qiankun_hm` | 合并原 [#118](https://github.com/amazing-fish/ghost_VPD/issues/118)，承接 `TC-QK-230` / `TC-QK-230-SPOT-NAME` | 借助 [#322](https://github.com/amazing-fish/ghost_VPD/issues/322) 已验收的 `search-spot` 完成两账号/两园区真机重放晋级 |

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
