# 项目方向与执行安排

2026-11-04用户反馈落实见[执行安排](USER_FEEDBACK_20261104_EXECUTION.md)：搜索组合先准备三类收藏并独立读回，
组合语义保持待决；反馈分开用户提示、手机云端和车端DDI，新增动作绑定短提示留证。六条手工用例已收录，自动suite/实机验收仍待现场校准。

本页按对应代码基线维护工程能力、下一步验收和责任归属；具体运行须另记实际commit、APP/build、设备及来源资格。
工作机搜索的剩余验收见[搜索交接](WORKMACHINE_SEARCH_20261027.md)，手工用例以[十月来源及跨月差异](baselines/README.md)为准。
工程合入、动作发送、产品结论、资产成熟度和正式覆盖分别记账；以下交付不增加正式业务覆盖。
交付单位仍是可独立判定、重复执行、证据可追溯的VPD内功能用例；登录、解锁、系统弹窗和进入业务页属于前置能力。

2026-12-22 个人项目最小脱敏与分工口径：工作机仅隔离**本地截图/图片（`screen.png`、含内联截图的 `report.html`）与凭据密钥（`VPD_SECRET_*`、`config.local.json`）不上传 GitHub**；文字回执、结构化 UI 树诊断摘要与纯文本运行日志可按需回传云端用于定位与复核。工作机执行产出（`report.md` / `report.html` / `diagnostic_report.html`）与面向人类决策/跨机交接的 `report-for-human@v2.1.0` HTML 汇报严格分离、严禁混用。平台路线为 **Harmony 优先（OpenHarmony / HarmonyOS NEXT），后续演进 iOS / Android**。

## 已交付能力与使用边界

| 工程交付 | 当前可用范围 | 不能据此宣布完成的验收 |
| --- | --- | --- |
| [#112](https://github.com/amazing-fish/ghost_VPD/pull/112)、[#113](https://github.com/amazing-fish/ghost_VPD/pull/113) | 首页起点/目的地文案识别；坐标下发事实、最终坐标及受控协议框诊断 | 金桥实际到达路径、自然出现的起点分支、登录协议框checked后置；签名不证明车辆图内 |
| [#116](https://github.com/amazing-fish/ghost_VPD/pull/116) | 文本断言限定到唯一、完整可见的已登记当前树容器，拒绝跨行拼证 | 真实实体、列表完整性及字段产品契约 |
| [#120](https://github.com/amazing-fish/ghost_VPD/pull/120) | 两个搜索输入目标指向实际SearchField；空/非空查询共用结构状态依据，输入按navigation处理 | 清空中间值、实际新值及各现场后置；输入成功不证明搜索业务通过 |
| [#121](https://github.com/amazing-fish/ghost_VPD/pull/121) | 本次运行中更早、合格的独立read值可供后继输入和范围文本断言消费；保留源步骤/obs | 真实收藏集合/空态、实体字段、名称与编号维度及两账号/园区重放 |
| [#122](https://github.com/amazing-fish/ghost_VPD/pull/122) | 十月150条源快照及逐行跨月对应已入仓，九月151条保持历史 | 来源缺项、消失用例去向、列表新规则及逐例验收；63个非空自动化标记不是覆盖 |
| [#123](https://github.com/amazing-fish/ghost_VPD/pull/123) | 名称结果行目标按当前查询精确选取唯一同行，计入符合结构的已知屏外同名行；配套断言组核状态、实际输入及独立读值 | 不提供真实收藏源，不覆盖编号查询，不自动扩大资产人审范围 |
| [#125](https://github.com/amazing-fish/ghost_VPD/pull/125) | 当前乾崑前台、单栏首页及纯收藏夹接收行共同证明浏览tap，收窄宽泛收藏关键词误判 | 目标仍unverified；不证明完整收藏内容，不放行输入/清空或其他写入 |
| [#126](https://github.com/amazing-fish/ghost_VPD/pull/126) | 登记空查询下的受限电梯口目标，拒绝text/originalText冲突并在新观测撤权 | 目标仍unverified；不启用235，不证明标签选中、结果集合或组合规则 |

工程可靠性、Wave 0 与 NK3 阶段交付（截至 `main @ b67ddb1`）：

| 工程交付 | 已解决 | 仍保留的边界 |
| --- | --- | --- |
| [#158](https://github.com/amazing-fish/ghost_VPD/pull/158)、[#396](https://github.com/amazing-fish/ghost_VPD/pull/396) | HDC 子进程剥离全部 `VPD_SECRET_*` 宿主环境变量，并在 `launch`/`stop`/`app_version`/`process_alive`/`foreground_and_alive`/`dump_tree` 强制 `_valid_part(bundle)` 校验 | 现场解锁仍须合规输入；离线单测不代替实机设备校验 |
| [#162](https://github.com/amazing-fish/ghost_VPD/pull/162)、[#172](https://github.com/amazing-fish/ghost_VPD/pull/172)、[#173](https://github.com/amazing-fish/ghost_VPD/pull/173)、[#178](https://github.com/amazing-fish/ghost_VPD/pull/178)、[#184](https://github.com/amazing-fish/ghost_VPD/pull/184)–[#191](https://github.com/amazing-fish/ghost_VPD/pull/191) | 动作未知中止、独占运行目录分配与符号链接隔离、规范观测续号、运行中断诊断、真实起止时间重放排序与同源来源校验 | 离线/CI 验证不代替真机业务验收或正式覆盖 |
| [#385](https://github.com/amazing-fish/ghost_VPD/pull/385)、[#386](https://github.com/amazing-fish/ghost_VPD/pull/386)、[#389](https://github.com/amazing-fish/ghost_VPD/pull/389)、[#391](https://github.com/amazing-fish/ghost_VPD/pull/391) | Wave 0 自动息屏保活（默认 15 min > 10min，含 `observe`/`act`）、四态 `verdict_evidence` + 轻量 `metrics`、离线单文件 `report.html`、漂移隐私清理与损坏观测显式回退 | 含图本地报告严禁上传 GitHub；离线 HTML 维持原图内联 |
| [#392](https://github.com/amazing-fish/ghost_VPD/pull/392)（D4） | `suite` 分级熔断（`case_isolated` 延迟交接继续执行、`fatal_device` 单设备熔断、`fatal_suite` 全套件中止） | 跨设备并发调度策略仍以后续实机演练校准 |
| [#393](https://github.com/amazing-fish/ghost_VPD/pull/393)（`PR-W1`）、[#394](https://github.com/amazing-fish/ghost_VPD/pull/394)（`PR-W2`）、[#396](https://github.com/amazing-fish/ghost_VPD/pull/396) | `report_model.py` 5 类报告单源 MD/HTML 同构 + `report-for-human@v2.1.0` 强分离；Console 只读工作台、默认 **`verify=delta`**（首尾 4 KiB 锚点，按需 `?verify=full`）、沙箱 CSP `report.html`、只读 `/api/handoffs`、`FRAME_SOURCE_FACTORIES` 与 URL token 清除 | 详见[运行监控](../vpd_skill/references/console-monitor.md)；`/api/handoffs` 写操作（claim/resolve）与 `/api/input` 安全策略联锁归属 `PR-W3`（v0.5） |
| [#395](https://github.com/amazing-fish/ghost_VPD/pull/395)、[#396](https://github.com/amazing-fish/ghost_VPD/pull/396) | `HdcDevice.launch` 拆分 `module:ability`（修复 `TC-HM-S01` `10104001`）、`qk_car_select` 展开态 `obs-0009` 纯 Image 分支及 `_confirm_car` 纯 Image 回退重开列表 VIN 核验 | 折叠屏 `HOP-AL00` 纯 Image 路径尚缺真机复验回执 |

具体语法、限制和合成示例见[执行契约](../vpd_skill/references/contracts.md)。以上能力沿既有 `Observer → Executor/Dispatcher → Verdict → Case` 交付，不增设平行执行、规划或判定引擎。

## 下一阶段：v0.4 验收收口与 v0.5 / NK3 `PR-W3` 拆分

当前资产盘点（`main @ b67ddb1`）：全库 **52 条用例**（`13` `regression`、`30` `draft`、`9` `exploration_record`），业务回归 **`11/32`**（`business_k89_map = 9/10`、`business_vpd_core = 2/22`，含已完成晋级的 **`TC-QK-230` v6 `regression`** 与 `TC-QK-230-SPOT-NAME`）+ `framework_smoke = 2/10`；`capability_adopted = 12/52`；十月 OneBox 基线 **150 行**。历史伞状单 `#65` / `#80` 及 `#108` / `#118` / `#45` 均已关单归档，实时总台账以 [`ISSUES_MASTER_LEDGER.md`](ISSUES_MASTER_LEDGER.md) 为准。

| 阶段 | 活跃单一归属 | 维护侧 / 工作机下一步与完成边界 |
| --- | --- | --- |
| **v0.4 验收收口（5 条活跃主单）** | [`#390`](https://github.com/amazing-fish/ghost_VPD/issues/390)（v0.4 验收总单）、[`#343`](https://github.com/amazing-fish/ghost_VPD/issues/343)（展开态/Image 车标）、[`#376`](https://github.com/amazing-fish/ghost_VPD/issues/376)（同型多车与纯 Image 切车）、[`#377`](https://github.com/amazing-fish/ghost_VPD/issues/377)（`TC-QK-230` / `submit_enter`）、[`#344`](https://github.com/amazing-fish/ghost_VPD/issues/344)（充电退化卡拒止） | `K-MOT-001/002` 对 `motor_hm 3.0.4.241` 的 `applies_to` 版本范围裁定；补齐 `TC-QK-230` 4 项基线实机参数并实测；在折叠屏/Image 车型上复验 `#343`/`#376`；复现验关 `#344`；推进 `TC-QK-242` v7 与 Wave 1 `B1`（`TC-QK-250~258`）实机首跑后切 v0.4 tag（`W0-DEC-3`） |
| **v0.5 / NK3 `PR-W3` 与平台演进** | Console `PR-W3`、智行登录（`#247/#332/#333`）、泛化与扩展（`#111/#135/#136/#56/#346/#347`） | 交付 Console 鉴权 `POST /api/handoffs/<id>/claim|resolve`、`/api/input` `Dispatcher`/`policy` 联锁与可取消流关闭；按 `docs/CONVERGENCE_GOVERNANCE.md` 持续拆解高 CC 热点模块并压降延迟导入；Harmony 站稳后通过 `FRAME_SOURCE_FACTORIES` 与平台无关设备契约推进 iOS / Android 适配 |
| **显式冻结（Stop-Doing）** | `#54/#58/#82/#134/#142`（混合表面/高阶手势）、`#254`（WeLink 外部通知，归属独立 `welink-local-agent-bridge`）、`#109`（空态产品拉锯）、实车运动 `TC-QK-103` 与长时任务 `TC-QK-228` | 维持冻结直至维护者显式解冻 |

同一缺口只由单一活跃 Issue 维护验收条款；工作机提交文字回执、结构化诊断与最小复验，维护侧修改代码、建 PR、审完整 diff 与调用链，再按门禁合入。协作规则见[协作规则](ISSUE_COLLABORATION.md#工作机-issue-交接与维护侧审查)。

## 判定和执行纪律

先用当前、有效、独立于被测结果的证据确定适用分支，再执行产品断言：明确不适用为not_applicable；
缺失、过期、矛盾为适用性未知，继续取证或pending；采集/执行异常保留error及归因；策略、预算或外部输入正常交接为blocked。
全部分支不适用不得聚合为passed。产品pass/fail还须判据confirmed且适用；判据未确认不阻止原件或draft交付，确认不追改历史pending。

离线CI/Replay属于E1，不能冒充当前设备验收。raw HDC/uitest不作为绕过Dispatcher的默认路径；
车辆动作、其他副作用、清理及接管按[工作流](../vpd_skill/references/workflows.md)执行。
`act swipe`已支持已知唯一滚动容器内的相对起止点及显式px/s；实际设备工具与表面效果仍沿#58核验。
正式资产不写像素、不写死特定车辆/园区/车位，未知表面不静默改为普通滚动。折叠态可继续取证，其他形态另行补测。

## 历史与详细证据索引

- [全量 Issue 总台账](ISSUES_MASTER_LEDGER.md)与[收敛治理与结构熵棘轮](CONVERGENCE_GOVERNANCE.md)：实时库存、开放单队列、AST 棘轮上限与 Stop-Doing 边界。
- [十月当前来源、九月历史映射](baselines/README.md)：快照ID区分版本；不覆盖九月，不把旧映射改前缀当新验收。
- [工作机搜索源件存档](evidence/workmachine-search-20261027/README.md)与[session-s293历史现场](WORKMACHINE_SEARCH_EVIDENCE_20261027.md)：历史原件不随工程合入改写。
- [K89逐例交付](K89_0228_CASES.md)、[main补交付索引](evidence/K89_MAIN_DELIVERY_20261027.json)、[批次验收](BATCH_ASSET_ACCEPTANCE.md)：保留各自固定基线和批准范围，不作为实时库存。
- [架构评估](ARCHITECTURE_REVIEW.md)：main@281e420的职责与依赖、技术债/冗余（P1–P8）、目标结构与分阶段收敛计划；固定基线快照，不作为实时库存。新的改动仍落在现有链路。
