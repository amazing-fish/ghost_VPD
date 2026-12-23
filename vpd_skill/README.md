# vpd_skill：VPD 手机 APP 智能测试 Skill v0.4

供 Agent 使用的工程化测试 Skill：Agent 读 [SKILL.md](SKILL.md) 做理解、计划、判断与沉淀；
确定性执行器 `vpdtest`（Python，零服务依赖）负责设备操作、观测、超时、证据、判定与安全边界。
当前工程能力、业务缺口和工作机分工见[项目方向](../docs/PROJECT_DIRECTION.md)；历史初版 Skill v0.1 交付清单与边界见[v0.1 交付清单（历史基线）](../docs/V01_SKILL_DELIVERY.md)；下述阶段与验证记录保留各自历史范围。

- **v0.4.0 交付范围（Harmony 优先，后续演进 iOS / Android）**：**HarmonyOS NEXT + 乾崑 APP（`com.yinwang.qiankunapp.hm`）**已在真机达成 `11/32` 正式业务回归（全库 52 条用例：K89 地图 `9/10` + VPD 核心 `2/22`，`cap_adopted=12/52`，`TC-QK-230` v6 搭载 `requires_capabilities: vpd_ready` 真机 4/4 通过）；**鸿蒙智行（`app.huawei.hmos.motor`）**保持基础冒烟 `TC-HM-S01`（PR `#395` 修复 `module:ability` 启动）与 `TC-MOTOR-HM-002`（PR `#398` A1 已解除 `K-MOT-001/002` 过严 `3.0.3.200` 版本锁定；智行登录能力 `#247/#332/#333` 后置 v0.5）。
- **Wave 0 / NK3 与 v0.4.0 收口能力（PR `#389` + `#391–#400`）**：`run` / `suite` / `explore` 及 `observe` / `act`（亮屏解锁态）默认自动提升息屏时间至 **15 分钟（>10min，`--keep-awake`）**；`suite` 支持 D4 分级熔断（`case_isolated` / `fatal_device` / `fatal_suite`）与 `--data KEY=VAL` 自动路由（`v04_qiankun_regression` 10 条车架号无关基线套件，`E1`/`E1b`）；`report_model.py`（`PR-W1` + `E3-2`）单源同步产出 5 类 **`report.md` + 单文件离线 `report.html`**（含 D4 熔断与完整 64 位可领取 `event_id` 摘要、关键点 `verdict_evidence`、损坏观测回退横幅与轻量 `metrics`，严格隔离于 `report-for-human@v2.1.0`）；`B1`（PR `#398`）将运行期经验候选隔离至 `runs/.experience-candidates/`（零工作树污染）；`E2`（PR `#399`）将不支持停车场声明式归类为 `blocked / environment`；`E3-3`（PR `#398`）提供 `unlock --status`/`--clear-guard`；Console（`PR-W2` + PR `#396/#400`）提供只读工作台、`verify=delta` 锚点增量扫描、沙箱 `report.html`、支持原子能力 `events.jsonl` 有界回退的只读 `/api/handoffs` 及 `FRAME_SOURCE_FACTORIES`；PR `#400` 同步补齐 `login_block_texts` 未登录识别与 `_ensure_car_tab` `out_of_app`/前台查询失败止损护栏。
- **v0.4.0 已验证与已知限制（诚实边界）**：真机已核验 SGT-AL10 K89 9/9 + `switch-vehicle` + `TC-QK-230` v6 4/4，及 `HOP-AL00`（`#390` c10）D4 / `B1` / `E1`/`E1b` / `E3-2` / `E3-3`（`unlock --status`）/ Console `keep_awake` 覆盖与恢复；离线 CI 全量通过结构熵棘轮、`case readiness`、`A1` 跨版本规则解锁、`E2`、`E3-3`（`--status`/`--clear-guard`）与 PR `#400`。已知限制转入 **v0.5**：`#343/#376` 纯 Image 车名待任意真机实采核销（不绑定折叠屏）、`#377/#344` 与 `E2` 现场不支持停车场真机补测、`HOP-AL00` 展开态登录面板 `Scroll` 裁切（`visible_fraction ≈ 0.295`）、`motor_hm` 未登录态 `settings` / `3.0.4.241` 已登录冒烟（跨版本 `A1` 真机签收）与登录能力（`#247/#332/#333`）、`TC-QK-242` v7 / Wave 1 `B1` 晋级、OCR `#347` 及精简 `PR-W3`。
- 登录、切车、改收藏等受控副作用按当前policy申请运行时`--authorize`；进入VPD和算路（含沿途找车位、唤醒车辆，见 DEC-214）沿已委派任务许可，仍核真实控件语义。车辆运动另需`--supervisor`与用例`safety`；自动探索不带运动授权。
- 首版选型依据：当时连接Harmony真机（SGT-AL10，OpenHarmony 7.0，已装3.0.3.200），原工程Harmony选择器最完整（`MOTOR_HARMONY_CONFIG`）；首版切片覆盖页面切换、状态识别、弹窗和定位变化，不需要车辆授权。
- 与原工程的关系：从未 import 原 `app` 包；原工程代码已从主干删除，只保留在提交 `90545b9`。当时的复用边界见 [references/repo-reuse.md](references/repo-reuse.md)。

## 目录

```
vpd_skill/
  SKILL.md                 Agent 指令（精炼）
  references/              按需加载：契约、能力模型、工作流、Console 工作台、报告同构、知识与 RSI、宿主接入、复用边界
  vpdtest/                 执行器（CLI: python -m vpdtest）
    devices/harmony_hdc.py 真机适配（hdc / uitest / aa / bm；bundle 校验与 VPD_SECRET_* 剥离）
    devices/replay.py      离线替身设备（回放 world.json）
    keep_awake.py          自动息屏保活（熄屏时间 >10min，默认 15min，覆盖 run/suite/explore/observe/act/console）
    evidence.py            单源关键点结论截图依据（verdict_evidence）、损坏观测回退与轻量维测（metrics）
    report_model.py        5 类报告（run/suite/explore/session/diagnostic）单源只读视图模型（PR-W1）
    report.py / report_html.py  双态报告渲染（Markdown + 零 CDN 单文件离线 HTML，严禁上传 GitHub）
    console/               本机只读工作台、投屏帧流（FRAME_SOURCE_FACTORIES）、verify=delta 监控与只读 handoffs（PR-W2）
  data/
    policy.json            运行边界（APP 白名单、禁止文本、副作用授权、预算）
    apps/motor_hm/         app.json / targets.json（定位策略）/ states.json（状态签名、中断、recipe）
    apps/qiankun_hm/       同上，另有 flows.json（参数化流程：登录、切车、进入 VPD、算路、收藏等）
    knowledge/             items.json（有来源的知识）、text_cases/（文字用例）
    cases/  suites/        结构化用例与用例集
    experience/<app>/      已采纳 overlay 与 ledger（仅经 experience adopt/rollback 显式写入；运行期候选隔离在已 gitignore 的 runs/.experience-candidates/<app>/）
  fixtures/worlds/         回放世界（合成数据）：motor_hm_*（base / drift / popup / locked / typo / crash / compact / fold / motion）、
                           qiankun_hm_base（未登录、有故障）/ qiankun_hm_ready（已登录、无故障）
  tests/                   pytest
  scripts/demo_offline.py  离线闭环演示
```

## 安装（Windows / PowerShell）

前提：Python 3.12+，建议使用 3.12.x（当前固定依赖与 CI 的基线）；真机需 `hdc`（DevEco Studio 或 OpenHarmony SDK 的 toolchains 目录）加入 PATH，手机开启开发者模式并授权 USB 调试。

```powershell
cd <仓库>\vpd_skill
# 首次若提示脚本被禁止执行：
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
.\install.ps1                  # 创建 .venv、安装固定版本依赖、生成 config.local.json、执行 doctor
.\install.ps1 -LinkSkill       # 另外把 Skill 挂到 %USERPROFILE%\.claude\skills\vpd-app-test（Claude Code）
.\install.ps1 -IndexUrl <公司 pip 镜像>
```

依赖只有 `lxml`、`opencv-python`、`numpy`（与原工程版本一致）和 `pytest`；不需要数据库、Redis、Flask 或网络服务。
- **可选流畅投屏依赖（`hmdriver2==1.4.3`）**：如需在 `vpdtest console` 中启用高帧率 `uitest` 帧流，可在 `.venv` 中按需手动安装 `.venv\Scripts\python.exe -m pip install hmdriver2==1.4.3`（刻意不写入 `requirements.txt` 以保持离线 CI 依赖最小化）；未安装时自动回退至 `snapshot_display` 轮询（约 1.5fps），不影响回归、探索与只读监控功能。
固定的 NumPy 2.5.2 要求 Python >=3.12。安装器在安装依赖前同时检查指定的 Python 和已有 `.venv`；
旧虚拟环境不会被自动删除或升级。若版本过低，先将 `.venv` 移到其他位置保留，再用 `-Python <Python312路径>` 重建。
日常 CI 改在本机执行，统一入口见[本地 CI](../docs/LOCAL_CI.md)。Linux 和 Windows 的 Python 3.12 执行同一套 pytest，Windows 默认还走 `install.ps1` 安装与现有 PowerShell 入口测试；
这是离线平台验证，不能代替 APP/build 或真机验收。当前是否通过以对应提交、平台和依赖版本的本地 `result.json` 与测试日志为准；一个平台通过不等于另一平台也通过。

## 配置

`config.local.json`（已 gitignore）：

```json
{"device": "hdc:<serial>", "app": "motor_hm"}
```

- `device`：`hdc:<serial>`（`hdc list targets` 查看）或 `replay:<world>.json`。命令行 `--device` 优先。
  示例配置不设默认设备：两处都没有时命令报"未指定设备"（退出码 3），不会静默跑回放。
  早期 `install.ps1` 生成的 `config.local.json` 带 `"device": "replay:motor_hm_base.json"`，测真机前请改掉或删除该键。
- 环境变量 `VPD_WORKSPACE` 或 `--workspace` 可指向另一份 `data/`（例如团队共享的知识与用例）。

## 运行（完整操作与工作机验收见 [用户操作手册](../docs/USER_MANUAL.md)）

> 提示：日常使用推荐由挂载了 [SKILL.md](SKILL.md) 的工作机 Agent 自动执行以下 `vpdtest` 命令并回传结构化纯文本汇报；`suite` / `run` / `console` / `unlock` **不接受 `--app`**。

```powershell
# 1. 环境与解锁守卫自检
.\vpdtest.ps1 doctor --app qiankun_hm --device hdc:<serial>
.\vpdtest.ps1 unlock --status --device hdc:<serial>
.\vpdtest.ps1 case readiness

# 2. 乾崑 v0.4.0 核心非控车回归套件（10 条，参数化选车，默认不写 data/experience/）
.\vpdtest.ps1 suite v04_qiankun_regression --device hdc:<serial> --keep-awake 15 --authorize vehicle_selection --data vin_tail=<VIN尾号> --fail-on failed error
# 乾崑单条复测与收藏车位用例（需 4 项收藏参数时单跑）：
.\vpdtest.ps1 run TC-QK-240 --device hdc:<serial> --keep-awake 15 --authorize vehicle_selection --data vin_tail=<VIN尾号>
.\vpdtest.ps1 run TC-QK-230 --device hdc:<serial> --keep-awake 15 --data fav_spot=<车位名> --data fav_spot_floor=<楼层> --data fav_waypoint=<路点> --data fav_waypoint_floor=<楼层>

# 3. 单命令原子能力（登录 / 切车 / 进 VPD / 搜车位 / 算路，凭据经 VPD_SECRET_* 或 config.local.json 注入）
$env:VPD_SECRET_QIANKUN_PHONE = '<账号>'; $env:VPD_SECRET_QIANKUN_PASSWORD = '<密码>'
.\vpdtest.ps1 login --app qiankun_hm --device hdc:<serial> --authorize account_state
.\vpdtest.ps1 switch-vehicle --app qiankun_hm --device hdc:<serial> --vin-tail <VIN尾号> --authorize vehicle_selection
.\vpdtest.ps1 enter-vpd --app qiankun_hm --device hdc:<serial> --vin-tail <VIN尾号> --authorize vehicle_selection --ensure-home

# 4. 鸿蒙智行基础框架冒烟与人工交接领取
.\vpdtest.ps1 suite cap_framework_smoke --device hdc:<serial> --keep-awake 15
.\vpdtest.ps1 handoff <64位event_id> --claim

# 5. 离线演示与离线单测（不需要真机；含历史离线控车回放演示 TC-QK-103）
.\vpdtest.ps1 run TC-QK-103 --device replay:qiankun_hm_ready.json --env account_state=logged_in --authorize vehicle_motion --supervisor 离线演示
.venv\Scripts\python.exe scripts\demo_offline.py
.venv\Scripts\python.exe -m pytest -q tests
```

每次运行输出到 `runs/<run_id>/`：`report.md`、`report.html`（离线单文件图文报告，含内联结论依据截图，**严禁上传 GitHub**）、`run.json`（或 `suite_summary.json` / `exploration.json` / `session_report.json`）、`events.jsonl`、`obs/<id>/{observation.json, tree.json, screen.png}`；未捕获异常中断另落 `run_diagnostic.json` 与 `diagnostic_report.html`。
按 #32 裁决，UI 树、事件、运行汇总与截图保留采集原文，不脱敏，也不因系统覆盖物或窗口查询失败停止取证。截图仍受 APP 白名单约束，业务树仍要求属于本次目标 APP 且观测新鲜；空业务树另留整屏诊断证据。`runs/` 已 gitignore。用例中的账号/密码继续写成 `{"secret": "NAME"}`，由环境变量 `VPD_SECRET_NAME` 或 `config.local.json` 的 `secrets` 提供；生成资产保持外置参数引用。

探索/会话/母版实例资产须经 `case review-route` 分流与有效 `case approve` 记录才能晋级或批量使用；
单条未审核诊断仍标 informal。审核不 confirm 产品要求、不授予设备动作，也不自动提升成熟度。

**不知道怎么审批？** 看[资产审核：你需要决定什么](references/asset-review-quickstart.md)。你只需审核 Agent 提交的具体用例与证据；命令和记录由 Agent 处理，不需要一次审批整个库存。当前 Console 没有审批按钮。

240/241/243 显示规则可由 `case instantiate --input <json>` 预览为字面冻结实例，
`--write` 只新建未审核 draft，不运行设备、覆盖旧例或继承旧确认。需要独立预期与已登记专用 scope；
新通用 Oracle 仍为 unconfirmed，当前未登记生产 scope。见[母版与实例边界](references/case-templates.md)。
未校准的候选范围可先用 `case inspect-scope --input <json> --evidence-dir <目录> --obs-id <ID>`
只读检查历史证据，见[scope 诊断](references/scope-inspection.md)。这不登记校准或生成业务预期。

`act` 的进程退出码 0 表示命令已处理，不能据此认定点击成功：读取 `action_status`、`dispatched`、
`effect_unknown` 及 `result.outcome`。`policy_denied` / `dispatched=false` 是明确拒发。
`--point x,y --basis <依据>` 的坐标是当前窗口内整数 **px**，不是 vp 或 0..1 比例；须先在同一会话 `observe`。
真正送入 Dispatcher 的 APP 目标坐标记录在 `attempts[].dispatch_coordinates` 和 dispatch 事件的 `coordinates`，
均写明 `system=px`；下发不等于控件状态已改变。

乾崑已知一键登录页若协议 Checkbox 无 text/id，不用裸坐标绕过：在已授权账户操作的任务中，
使用 `act tap --target qk_protocol_unchecked --authorize account_state`，随后 `observe` 核对该节点 `checked=true`。
匿名后备定位只接受“欢迎登录”标题＋可点击“本机号码一键登录”按钮、无 Dialog、唯一可见且未勾选的匿名 Checkbox；
其他页面、已勾选、多复选框或未知布局拒发。这只是受控单步替代路径，未扩展密码登录 flow 的条件，也不证明完整一键登录已经验收。

回归、探索、单步决策、探索转用例、经验晋级的完整步骤见 [references/workflows.md](references/workflows.md)
与 [references/knowledge-rsi.md](references/knowledge-rsi.md)。

## 人工 Console 与只读工作台（Windows / PowerShell）

```powershell
.\vpdtest.ps1 console --device hdc:<serial>
.\vpdtest.ps1 console --device hdc:<serial> --source snapshot
.\vpdtest.ps1 console --device hdc:<serial> --view-only
.\vpdtest.ps1 console --no-device
```

- **作用域**：`console` 面向本机设备与工作区 `runs/`，**不接受 `--app` 参数**（传 `--app` 返回退出码 3 `UsageError`）。
- 打开启动时输出的本机 URL（页面读取 token 后立即经 `history.replaceState` 清除地址栏 `?token=`）。HTTP 服务开始监听后，画面还需要等待首帧；首帧未就绪、画面不是 live 或帧龄超过 2 秒时，坐标和文字操作会明确拒绝，键盘返回／唤醒等恢复操作仍可使用。
- `--source auto`（默认）和 `stream` 经 `console/frames.py` 的 `FRAME_SOURCE_FACTORIES` 按设备后端解析帧流（Harmony 需可选安装 `pip install hmdriver2==1.4.3`，不写入 `requirements.txt`；后续可扩展 iOS / Android 帧流）；缺少依赖、连续失败或持续静止时自动回退 `snapshot_display` 轮询（约 1.5fps）。帧流只在画面变化时出帧：出过首帧后约 5 秒无新帧标记为 stalled，再持续约 10 秒便自动回退；短暂静止后恢复出帧会重新计时。计时依据是完整 JPEG 帧，协议文字和未完成的帧不会让旧画面保持可操作状态或延后回退。`/api/status` 的 `fallback_reason` 和该 Console 运行目录的 `console_source` 事件记录回退原因。回退后保持快照模式，重新启动 Console 才会再次尝试高帧率帧流。
- `--keep-awake MIN` 复用 `keep_awake.py` 逻辑（若设备已有足够长的非 10000ms 覆盖则标记 `already_sufficient` 不重复改写，退出时按实记状态恢复）。
- **只读工作台（PR `#394` `PR-W2` + PR `#396` + PR `#400`）**：详情面板经 `/api/runs/<id>/view`（默认 `verify=delta` 首尾 4 KiB 锚点，支持 `?verify=full` 全前缀复核）按 `report_model.py` 展示概览/横幅、断言/覆盖、步骤/清理、安全/监视、知识/读数/选支与事件尾行，并提供关键点截图预览（`/api/runs/<id>/obs/<obs_id>/screen`）、沙箱 CSP 离线报告（`/runs/<id>/report.html`）与只读人工交接队列（`/api/handoffs`，支持嵌套 `verdict.action_required` / `suite_action_required.summary` / 对象形态 `case`，以及原子能力运行目录 `events.jsonl` 的符号链接安全有界回退解析）；详见 [references/console-monitor.md](references/console-monitor.md)。
- Console 是人工控制与只读观察入口，手动操作写入独立的 `console-*` 运行目录，不计为 Agent 自主用例或产品判据验证。已结束用例的卡片与详情同时显示离线回放/真机、运行性质及当时的资产审核状态；历史记录缺字段时明确显示未记录。断言的“已验证”只说明该次运行的证据，不把离线回放、非正式运行或单次通过计为正式 VPD 用例覆盖。

## 数据状态说明（重要）

- 以下有日期的库存及APP/build是历史快照，不作为实时库存或当前执行队列。
- 2026-10-14 主干 `9e006ec` 快照（PR #41 已合入）：89 条知识（12 confirmed、76 unconfirmed、1 deprecated）；30 条资产（20 draft、10 exploration_record），正式回归 0。K-QK-001 已退役，采用的 K-AV-001 仍为 unconfirmed 且限定原 debug 范围。#34 的原始真机证据与独立复跑仍待验。
- 产品通过/失败要求每条 Oracle 明确 confirmed 且适用；入口选定、设备操作成功或框架 pytest 通过均不代替产品判据确认。人工 `knowledge confirm` 仍是独立治理动作。
- PR #36保留为历史来源，PR #41收敛的19条候选不计正式VPD覆盖。原文取证、策略误报、人审及后续确认语义工程已分别交付；剩余来源、实际业务和人审/重放须按当前方向逐项验收，不能沿用旧“先处理#42/#43”的队列。
- `car_tab` / `my_tab` 的状态签名已在真机（3.0.3.200）上校准：选中态 `selected=true` 标在 `TabBar` 下可点击的 `Column` 容器上，而非文字节点，见 `states.json` 的 `source`。`settings` 签名与 `update_dialog` 中断仍是 `review: pending`，需在真机上核对后改为 `reviewed`。

## 屏幕形态

- 形态分档在 `data/layout.json`：窗口宽度 vp = px ÷ 像素密度，默认 sm < 600 vp ≤ md < 840 vp ≤ lg。直板机竖屏都在 sm；
  折叠屏展开一般在 md 以上。阈值改这里即可，不改代码和用例。
- 回放世界：`motor_hm_base`（真机参数直板）、`motor_hm_compact`（小直板，压缩）、`motor_hm_fold`（折叠屏展开，左右分栏）。
  后两个是合成数据，只验证执行器，不代表鸿蒙智行的真实布局。

## 验证情况

下表包含历次采集与验证记录；旧 APP/build 的结果不表示本次已重新完成真机验证。取证行为以当前 #32 契约为准。

| 项 | 方式 | 结果 |
|---|---|---|
| hdc 输出解析（锁屏、错误序列号、包不存在时退出码为 0） | 真机采集的输出 → 单元测试 | 通过 |
| 目标不在前台时 `dumpLayout -b` 返回空占位树 → 识别为 `empty` 而不是"元素不存在" | 真机现象 → 单元测试 | 通过 |
| 前置检查：锁屏 / 解锁、亮屏、APP 版本 | 真机 `doctor` | 锁屏时 `screen_unlocked=false`；解锁后四项通过，版本 3.0.3.200 |
| APP 取证边界：只取目标业务树，截图采用 APP 白名单 | 离线回放 + pytest | 覆盖窗口/窗口未知照常取证；白名单 APP 切换保留截图、旧业务树 stale；未白名单或未知前台不留截图 |
| 满足预期判通过 / 违反预期判失败 / 锁屏与环境事实不足判阻塞 / 判据未确认或缺失判待确认 / 崩溃判失败 / 空树上的"不存在"断言不可判定 | 离线回放 + pytest | 通过 |
| 工具恢复不擦除首次异常；未评审弹窗不自动关闭；从不点击「更新」 | 离线回放 + pytest | 通过 |
| 定位漂移 → 经验候选 → 跨 3 用例 × 2 世界验证 → 采纳 → 回滚 | 离线回放 + pytest | 通过 |
| 探索（禁止文本跳过、覆盖声明）→ 探索记录 → 补齐并人工 approve → 两次新运行重放 → replay_verified；无真机重放拒绝晋级正式回归 | 离线回放 + pytest | 通过 |
| 无 UI 树页面走模板定位；模板多处匹配拒绝点击；无树时拒绝盲点坐标 | 离线回放 + pytest | 通过 |
| 真机执行完整用例 TC-MOTOR-HM-001（爱车 → 我的 → 上滑找到设置 → 返回） | 真机 `run` | 首次运行 S1 失败，定位为选中态签名写错（属性在容器上），校准后重跑 4 步全部执行成功，8 次动作约 39 s；结论为"待确认"，因为判据 K-MOT-* 未确认 |
| 真机探索 | — | 未运行：设置页含开关类控件，已加 `deny_node_types` 拒绝点击，但尚未在真机上验证 |
| 读取像素密度与折叠状态 | 真机 `doctor` | Mate 80 Pro Max：1320×2848 px，密度 3.375 → 391.1 vp（sm 窄屏），折叠状态 UNKNOWN、无 foldscreen 参数 → 直板 |
| 形态自适应后真机重跑 TC-MOTOR-HM-001 | 真机 `run` | 4 步全部执行成功；「设置」在可滚动 List 容器内上滑 1 次后找到，可见比例 100%；结论"待确认"（判据未确认）。重跑前一次运行因 hdc 通道重建（`E000004`）中断，据此修正为"观测失败·环境" |
| 新逻辑重放既有真机记录（11 次观测） | 本地真机树 → 新的状态识别与定位 | 页面状态与点击点和原记录完全一致；真机树不入库 |
| 乾崑 TC-QK-101：登录→切车→进入 VPD→默认车位算路，故障时「开始」置灰（opacity 0.4）→ A1/A2 观测成立 | 离线回放 + pytest | 通过（判据未确认 → 待确认）；按 #32 契约，输入后树和截图保留原文证据，参数汇总保持外置引用 |
| 乾崑 TC-QK-102：随机拖动地图、随机点选车位、收藏、重命名、设标签，按新名字搜索并算路，读到距离 356；清理后取消收藏 | 离线回放 + pytest | 通过（地图/收藏/标签控件都是假设，世界按假设搭建） |
| 乾崑 TC-QK-103：激活→运动中 TOR 提示→暂停→后台 10 s→拉回→继续→泊入完成；看门狗 armed/stopped ×2，无安全停止 | 离线回放 + pytest | 通过；故障世界在「开始」处判阻塞且不点击；车辆在后台自行恢复运动的变体由 moving_states 观测挂上看门狗 |
| 缺密钥 / 缺授权 / 缺监护人 | 离线回放 + pytest | 运行前判阻塞（环境），一步都不执行 |
| 同一用例跑三种形态：真机参数直板（391 vp）、小直板（360 vp，「设置」被底部导航遮住）、折叠屏展开（733 vp，左右分栏） | 离线回放 + pytest | 三种形态均通过；反例测试确认按 bounds 中心点击会点到底部导航、按整屏中线滑动滑不动左栏、整窗匹配会把设置页认成「我的」 |
| 现场选择器 `--select`：多匹配 / 被列表裁掉 / 只露一截都不下发并给出诊断；唯一匹配时证据记下节点、点击点、窗口与形态 | 离线合成世界 + pytest（`test_goal_loop.py`） | 通过 |
| 下发前复核：页面在观察与下发之间移动 → `target_stale`；前台被切走 → `foreground_changed`，都不下发 | 离线合成世界 + pytest | 通过 |
| 会话轨迹：成功、多匹配被拒、参数错误被拒、进程中断按顺序保留；`from-session` 排除动作必须写理由，中断的动作默认保留 | 离线合成世界 + pytest | 通过 |
| 判定修正：断言引用不存在的步骤 → 阻塞；步骤未执行的断言列为"尚未验证"；判据版本范围不符/未知 → 待确认；必需清理失败 → 阻塞；未确认安全停止优先于产品失败且保留产品失败 | 离线回放 + pytest | 通过 |
| 用例成熟度与产品状态：两次一致失败 + `--known-issue` → `known_failure`，预期不变，之后重跑报告"仍按同一特征复现"；通过与失败混合拒绝晋级 | 离线回放 + pytest | 通过 |
| `knowledge search`：K-AV-010（debug 版阔折叠观察）在 1.0.26.100 直板上适用性为"未知"，K-QK-USR-003 未确认不能作判据，来源是观察的"产品规则"标为现场观察 | pytest + 真实知识数据 | 通过 |

## 仍未验证的边界

- 真实弹窗文案、崩溃/无响应提示文案；PR `#398`（`A1`）已解除 `K-MOT-001/002` 对 `3.0.3.200` 的过严版本锁定，`motor_hm` 当前仍待 v0.5 补齐未登录态 `settings` 状态识别、`3.0.4.241` 已登录态冒烟复测及 `TC-MOTOR-HM-003` 真机运行。
- 折叠屏、平板、横屏、分屏/悬浮窗：只有离线合成世界验证。鸿蒙智行在宽屏上的真实布局（导航是否移到侧边、是否分栏、分栏容器类型）、
  以及它在哪个 vp 宽度切换成宽屏布局（用户估计约 640 vp，ArkUI 默认 600/840 vp），都需要折叠屏真机确认后改 `data/layout.json` 和 `targets.json`。
- 折叠屏上 `hidumper -s DisplayManagerService` 的多屏与折叠状态字段、`const.window.foldscreen.type` 的取值，只按直板机输出推断，未见过折叠屏真机输出。
- 运行中折叠/展开、旋转：执行器会重新读取显示参数并记录 `layout_changed`，但没有真机或回放用例覆盖运行中切换。
- 真机上的模板定位（原工程模板图片 `app/assets/imgs/**` 从未入仓，需要用 `template-crop` 从真机截图重新裁剪）。
- 长时间运行、多设备并发、弱网与后台切换等扰动；多平台路线为 **Harmony 优先，后续扩展 iOS / Android 适配器**与其他 APP。
- 等待时间经验（`wait_timeout`）只在真机上才会产生，离线回放没有覆盖其自动生成路径。
- 乾崑：部分输入/状态和结果行已依据现场AA登记，范围与剩余复验见[搜索交接](../docs/WORKMACHINE_SEARCH_20261027.md)，不能再概括为“全部未核对”。地图/表面、收藏写操作、标签及算路等仍逐目标核来源和`status`；离线假设世界不认证真实控件或产品预期。
- 乾崑：算路是否会唤醒车辆（原工程把算路结果记为「上电成功」）、「泊入车位」「靠边停车」本身是否会让车移动（本 Skill 从严按 vehicle_motion 处理）、后台返回后车辆是否自行恢复运动，都未确认。
- 真机上的中文 `uitest uiInput inputText`：非 ASCII/含符号的文本按单引号包裹下发，未在真机上验证转义是否正确。
- 车辆运动的真机运行：没有在真机上执行过任何激活/继续；安全停止、运动超时（含 `wait`/后置条件等待期间、超时后才观测到停止）、
  监视期间进程死亡检测都只在离线回放中验证，控车闭环在真机验证前不能宣称可用。
- 现场选择器只覆盖有 UI 树的页面：地图等自绘区域（XComponent）、无树页面、纯视觉定位不在覆盖范围内。
- 下发前复核每次多取一次 UI 树（真机约 1~3 s）。`act` 的动作预算按会话事件累计；已下发、发送事实未知及未完成手势请求沿现有规则保守计数。每次执行结果顶层回显 `budget.used/max/remaining`，达到80%时提前提示，耗尽时给出原因与恢复指引；自动解锁仍按物理动作计费。字段及边界见[宿主接入契约](references/host-integration.md#单步会话预算)。

#34候选资产的修订范围、18/19结构lint（218规则缺失）、来源/校准/XP状态及尚未核验的真实证据见[批次验收对账](../docs/BATCH_ASSET_ACCEPTANCE.md)。导入候选不自动人审，不计正式产品覆盖。

### 审核期间知识更新

`case approve` 在现有用例锁内截取一次只读知识快照，lint 和审核绑定使用同一版本。
若审核期间相关知识发生变化，审核记录保留已检查版本，命令返回及后续检查仍依据当前知识报告 `stale`；不会把未检查的新版本自动批准。无关知识变化不使审核失效。此机制不确认产品判据、不晋级资产，也不代替相应的独立审阅。

### 无清理副作用的导航用例

仅页面导航且没有待撤销数据时，可声明 `cleanup: []`、`cleanup_none: true` 与非空 `cleanup_note`，不要用额外返回或重启凑清理步骤。这是作者说明，不是副作用已验证或审批通过的结论，仍须按既有审核流程核验。声明不豁免既有副作用约束：申请 `user_data` 的用例仍必须有清理，车辆运动仍须安全停止。定义修改仍使旧审核失效，不能自动重签。
