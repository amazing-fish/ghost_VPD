---
name: vpd-app-test
description: VPD 手机 APP 智能自动化测试（v0.4，HarmonyOS：鸿蒙智行、乾崑）。用于按已确认文字用例做回归、在允许范围内做探索式测试、把探索结果转成候选用例、根据证据判定通过/失败/不涉及/待确认/执行异常/流程阻塞，以及沉淀和验证定位/执行经验。涉及 VPD APP 的 UI/UX、文案、导航、登录与切车、算路、有人监护的控车过程显示（TOR、运动中信息、暂停/继续、后台返回）、异常路径、无 UI 树页面时使用。不用于车端固定路线泛化测试；控车只在有人监护的授权运行中执行。
---

# VPD APP 测试 Skill v0.4

你负责理解目标、检索知识与用例、选择策略、解读结果与沉淀经验；**所有设备操作、状态采集、超时、
证据和安全边界都由 `vpdtest` 执行器完成**。不要绕过它直接调用 hdc/adb/uitest，不要自己写点击脚本。

运行方式（Windows PowerShell，在 `vpd_skill` 目录）：`.\vpdtest.ps1 <命令> ...`，输出为 JSON。
首次使用见 [README.md](README.md)；命令与字段细节按需读取下方参考资料。

## 工作流（从文字目标出发）

默认输入是一句测试目标，例如"测试收藏车位重命名后，重新进入地图是否仍能按新名称找到它"。路径是未知的：
不要先找一条现成用例或流程照跑，也不要先写完整业务脚本再执行。已有的 targets/flows/用例都是**可检索的经验**，
要在现场核对后才能用。

1. **拆目标**：要做哪些操作（收藏、重命名、退出再进入、搜索）、要证明什么（新名称仍能找到）、会产生哪些副作用
   （user_data 要清理；登录/切车/改收藏仍要 `--authorize`；已委派任务内进 VPD/算路无需逐次询问或该参数；车辆运动/车控仍要监护，探索永远不带运动授权）。
2. **检索知识**：`knowledge search <关键词…> --app <app> --device <spec>`。结果分三类读：
   **产品要求**回答"应该怎样"（只有 confirmed 且适用于本次版本/形态的才能作判据）；**操作经验**回答"可以怎样操作"
   （targets/flows/状态签名/校准笔记，看 status 与适用性）；**现场观察**回答"某次实际发生了什么"（不能证明"应该是什么"）。
   适用范围无法确认时就写"未知"，不要因为页面相似就当作适用。测试目标里的期望不等于已确认的产品要求：
   找不到独立判据时用 `knowledge add` 记一条 `source.type=test_goal` 的 unconfirmed 条目，结论会是待确认。
3. **前置**：`doctor --device <spec>` 只读检查。解锁是执行器自动调用的原子能力：`run` 的前置检查与动作下发前
   发现熄屏/锁屏时，先观察状态，再唤醒、上滑，必要时读取该设备映射的 PIN 输入一次；已解锁直接返回。
   查询失败、缺少 PIN 或 PIN 被拒时，按能力返回的证据与原因阻塞。离线/未安装、车辆未选好仍报告具体条件。**登录、选车、进 VPD 均已收敛为能力层原子命令，永远不要卡在未登录态或拆成 10+ 步手动 `act`**：已委派测试任务遇到「登录/注册」「本机号码一键登录」「其他登录方式」等未登录页时，只要 `config.local.json` 的 `secrets` 或环境变量 `VPD_SECRET_*` 已配置外置凭据，优先调用单命令原子登录 `.\vpdtest.ps1 login --app qiankun_hm --device <spec> --authorize account_state` 一键完成账号密码登录（内部自动处理「手动输入」防清空、`SelectOverlay` 遮挡回退、勾选协议与快速轮询；用例内继续复用 `ensure_state qk_target_account_ready` / `login_password_prod`），严禁停在未登录页反复等待人工登录（若测试目标明确为验证未登录态或登录页本身，如显式声明 `--env account_state=logged_out`，则保持未登录现场不自动登录）。同样地，按车架号切车使用 `.\vpdtest.ps1 switch-vehicle --app qiankun_hm --device <spec> --vin-tail <尾号> --authorize vehicle_selection`，进 VPD 首页使用 `.\vpdtest.ps1 enter-vpd --app qiankun_hm --device <spec> [--vin-tail <尾号> --authorize vehicle_selection]`（`vpd_entry` 随任务策略许可，无需逐次询问）。已委派测试任务可经 `vpdtest act launch` / `act resume` 主动拉起被测 APP，无需因前台是其他 APP 再次确认；拉起后重新观察，触摸和输入仍须确认当前前台属于目标 APP。
   **执行引擎能力前置与内联调用**：
   - 根字段 `requires_capabilities`（支持 `logged_in`、`vehicle_vin`、`vpd_ready`）：在所有业务步骤之前按序调用共享预算的原子能力；任一前置未就绪（如短信挑战、安全码、定位权限未开启、缺少外置凭据）时一律中止业务步骤并跳过 `cleanup`（保留现场），结论归因为 `blocked`/`error`、`product_verdict=pending`、`product_failed=false`。
   - 步骤内 `action: "capability"`：按步骤声明顺序执行；若遇 `action_required`（如短信/安全码挑战）同样立即阻断后续业务步骤并延后普通 `cleanup` 以保留接管现场，其余普通清理仍受 `after_dispatch` 归属与常规步骤中止规则约束。
4. **观察与探索**：每次 observe 先看关键 UI：`ui_alerts`（页面内的「加载失败」「解析失败」「请重试」等）非空就是异常，
   **先记录时间（obs 的 ts/obs_id）与截图，点右上角「反馈」填写时间、页面、异常原文、前一步操作、车辆、APP 版本并提交，
   再决定是否重试**；首次异常保留在会话和报告里，作为产品问题候选。
   `observe` 看页面与可点元素（label/type/id），`act tap|input --select "text=…"` 现场定位，
   或 `--target` 复用已登记目标。失败、被拒、超时都会留在会话里。允许修正定位、处理适用的弹窗、尝试其他入口；
   但如果原路径本身就是测试对象，替代路径成功不能替原路径判通过。
   资产名称/节点与现场不一致时，先按[资产偏差续行协议](references/asset-drift.md)判断；能安全完成同一目的就通过现有单步能力继续并告知测试人，不把每次改名升级成人工审批。未知效果、安全暂停、未授权副作用仍停止；原 run 不改判。
5. **固化**：`case from-session --session <s> --new-id <id> --app <app> --goal "<原文>"`。与目标无关的试探可以
   `--drop A4=理由` 排除，失败和效果未知的动作不能静默删掉：已下发后才报错/中断的步骤会保留并被 lint 标出，
   看 obs_after 确认实际效果后写 `effect_reviewed`（或写理由排除）。`--app` 必须与会话记录一致。补齐 purpose / preconditions / assertions
   （`oracle_refs` 必须独立于本会话）/ cleanup / `knowledge_used`（用了哪条知识、判断是否适用及理由、映射到哪一步），
   然后 `case lint`。晋级或批量使用前必须按[探索资产人工审核](references/workflows.md#探索资产人工审核30)
   先执行 `case review-route`：明确判据、当前证据充分且仅导航的资产可由独立 Agent 复核；
   知识未明/高影响须人确认，缺证据由 Agent 补齐，不反复请求签字。不得自审自批；单条诊断可先作 informal 取证。
   审核、产品判据确认、成熟度与动作授权分别办理，完整门槛见[晋级条件](references/workflows.md#晋级条件)。
6. **执行与判定**：`run <case> --device <spec> --authorize …`（批量回归用 `suite <suite>`，自 PR `#392` 起按 D4 分级熔断区分 `case_isolated` / `fatal_device` / `fatal_suite`，单条独立用例需人工核对时记入 `deferred_handovers` 不阻断其余独立用例）。同一用例如需多场景交叉确认（例如 `TC-QK-230` 首个收藏路点命中已知产品缺陷时同时核验第 2 个路点），使用可选运行参数（如 `--data waypoint_index=2`）或多场景套件（如 `suite v04_qk230_waypoints`）显式并列跑出各场景结果，**严禁改写或跳过第 1 个失败场景**。`run` / `suite` / `explore` 在 preflight 与解锁通过后，以及单步交互命令 `observe` / `act` 在设备处于亮屏解锁态时，**默认自动将手机熄屏时间提升至 15 分钟（>10min，`--keep-awake MIN`，传 `0` 关闭）；`run` / `suite` / `explore` 默认在结束时自动恢复覆盖前的熄屏时间（传 `--no-restore-keep-awake` 可关闭）**，防止长用例锁屏且不留状态残留。每次回归（`run`/`suite`）与探索（`explore`/`session`）均经 `report_model.py`（PR `#393` `PR-W1`）单源同步落盘 **`report.md` + 单文件离线 `report.html`**（共享同一观测帧的多条证据自动去重为单张卡片，超过 120 KiB 的大图内联时缩放为 ≤960px JPEG，磁盘原图保持无损 PNG），并在 `verdict_evidence` 中为 `passed` / `failed` / `error` / `blocked` / `pending` / `not_applicable` 绑定关键点结论依据截图（最新观测损坏回退时显式标记 `fallback_from_corrupt` 与告警横幅，白名单扣留时写明原因与 `screen_cover` 诊断路径；未捕获崩溃另落 `diagnostic_report.html`），同步写入轻量 `metrics` 供 Console 只读工作台（PR `#394` `PR-W2` / PR `#396`，`console` 为设备/工作区作用域、**不接受 `--app`**）消费。结论只取执行器的 verdict；读 report 的"结论依据截图""尚未验证的检查""清理""用到的知识与适用性"。执行命令退出码 2 或 `action_required` 表示需要人工接管。优先看 `human_handoffs`：已登记时先用 `handoff <event_id> --claim` 领取，只有 `acquired` 的宿主在原获准渠道处理；已领则核对先前回执，未登记或登记失败时直接在原任务提示。领取不等于发送；退出码 3 是命令或工具错误（含 `UsageError`），修正命令即可。`blocked` 时按 `findings[].detail` 逐项补齐条件（执行 error 需核对 execution.errors 的阶段与原错；退出码表见 [host-integration](references/host-integration.md)）。
7. **交接**：汇报用到的知识及理由、每一步对应的命令、证据位置（obs/截图与 `report.md`/`report.html` 路径，**本机含图报告严禁上传至 GitHub，亦严禁与 `report-for-human@v2.1.0` 决策/交接汇报混用**）、结论、未覆盖的范围，并分开说明离线回放与真机验证。下一位 Agent 只靠用例、知识和证据就能复测。

回归（执行已确认用例）、自动探索（`explore`，只在已声明状态上枚举）、交互探索报告（`session <name> --goal "..."`）与经验验证见 [workflows](references/workflows.md)。当前平台路线为 **Harmony 优先（OpenHarmony / HarmonyOS NEXT），后续演进 iOS / Android**；**v0.4.0** 聚焦 **乾崑 APP 非控车回归（`11/32` 业务回归）+ 探索闭环**（鸿蒙智行保持基础冒烟 `TC-HM-S01` 与 `TC-MOTOR-HM-002`），并已合入 PR `#398/#399/#400` 收口能力：`A1` 已确认规则解除过严版本锁定、`B1` 运行期经验候选隔离至 `runs/.experience-candidates/`（零工作树污染）、`E1`/`E1b` `suite --data KEY=VAL` 自动路由与车架号无关基线套件 `v04_qiankun_regression`、`E2` 声明式不支持停车场 `environment` 阻塞（不计工具/产品缺陷且不误熔断）、`E3-2` D4 报告摘要与完整 64 位可领取 `event_id`、`E3-3` `unlock --status`/`--clear-guard`，以及 PR `#400` 原子能力 `/api/handoffs` 源事件有界回退解析与未登录/`out_of_app` 导航止损保护。**已知限制后置 v0.5**：`#343/#376` 纯 Image 车名路径待任意真机实采核销（不绑定折叠屏）、`#377/#344` 真机冒烟复验、`HOP-AL00` 展开态登录面板 `Scroll` 裁切（`visible_fraction ≈ 0.295`）、`motor_hm` 登录（`#247/#332/#333`）与未登录态 `settings` / `3.0.4.241` 已登录冒烟、`TC-QK-242` v7 与 Wave 1 `B1` 实机晋级，以及精简 `PR-W3`（仅 Console handoff claim/resolve 与队列提示条）。

## 判定规则（硬约束）

- 通过/失败只来自"确定性证据 + 已确认判据（knowledge status=confirmed）"。判据未确认、冲突、缺失、废弃或状态无效 → 待确认。
- 结论：通过 / 失败 / 不涉及 / 待确认 / 执行错误 / 阻塞（与报告、CLI 的 `label` 一致）；另有归属：产品 / 工具 / 环境 / 需求不明确。
- 模型（包括你自己看截图）的 UI/UX 意见只能写成建议或 `visual_review` 建议断言，不能直接成为缺陷。
- 看到"待确认""阻塞"时如实汇报原因与缺口，不要为了得到通过去：删步骤、放宽断言、改 expect_state、
  加长超时到 policy 上限以外、把中断标成 reviewed、换成坐标盲点。
- 恢复只允许执行器内置的几种：重新观察；关闭**已评审的良性**中断（APP 内中断或已登记系统弹窗）；
  input 显式声明遮挡条件时按一次返回；幂等步骤重发；锁屏时自动解锁。完整列表见 [contracts](references/contracts.md)。首次失败永远保留在报告里。
- 判据要适用于本次运行：知识的 `applies_to`（版本、形态、账号状态）与实测事实比较，未知或不符 → 待确认。
  `--env` 只用于旧整例调度门禁，不是当前实测产品事实；业务判据需要独立现场证据。
  `conditions` 的正反证由当前观测自动读取，`step.when` 决定操作，`assertion.guard` 及 Oracle 的 `condition_requirements` 决定断言适用性。
  false→不涉及，缺失/过期/冲突→待确认，明确采集异常→error；禁止以开始可用或算路成功反推健康。
  读取报告的选支证据与逐断言覆盖；全部不涉及不能判通过。定义及作用范围见 [contracts](references/contracts.md)。
- 必需断言没执行到（前面步骤失败）→ 列为"尚未验证"，不推断成立；引用不存在的步骤 → 工具 error。必需清理未完成 → 不能判通过。
- 未确认的安全停止 → 结论阻塞并要求人工接管（`action_required`，CLI 退出码 2），产品失败仍保留在 findings 里。
- 用例成熟度与产品状态分开：稳定复现同一产品失败的用例可以 `case promote --known-issue <单号>` 固化，照常判失败，
  **不要改预期把缺陷变成通过**。

## 授权、密钥与控车

- 副作用按 `data/policy.json` 分类：task（vpd_entry、route_planning）随已委派的VPD测试任务许可，不逐次询问、不要求 `--authorize`；
  仍须明确目标副作用，报告记 task_policy 来源，旧显式参数可解析。硬禁止（不可逆账号变更、升级、支付、清数据）永远不做；gated（account_state、
  vehicle_selection、user_data）要 `--authorize <副作用>` 且目标声明同一副作用；
  supervised（vehicle_motion、vehicle_control）另需 `--supervisor`，vehicle_motion 还要用例 `safety`。缺任何一项 → 运行前判阻塞，一步都不执行。
- 账号、密码只写成 `{"secret": "NAME"}` 或单步外置占位符 `'${var:NAME}'`，值来自环境变量 `VPD_SECRET_NAME` 或本地 `config.local.json` 的 `secrets`。不要把用户在对话或配置文件里的明文/脱敏手机号、账号、密码、锁屏密码写进任何代码、用例、命令行或汇报回执；
  **登录原子能力交接边界**：仅在缺失外置凭据、命中新设备短信验证码挑战（`qk_sms_verify`）、安全码（`qk_safe_code`）、未知风控拦截或执行器安全停止（如 `state_indeterminate`，返回 `action_required`）时才暂停交接；此时必须原地保留页面（严禁冷启动或 `stop_app` 清除验证码现场）。
  解锁能力自动用于回归和动作恢复，也可通过 `vpdtest unlock` 单独调用。`config.local.json` 的
  `unlock_secrets` 按设备描述映射 secret 名（例如 `"hdc:<serial>": "LOCK_PIN_TEST"`），值从 `secrets` 或
  `VPD_SECRET_<名称>` 读取；不默认选择 LOCK_PIN。CLI 的 `--lock-secret` 仅用于显式指定键名。
  每位 PIN 输入前必须确认仍锁屏；状态为 False 或未知就停止，记录已输入位数。被拒或输入效果未知会保留
  `runs/unlock-guard-<设备摘要>.json`，该设备不再自动尝试；人工核对后清除此记录，不影响其他设备。
  按 #32 裁决，树、事件、运行汇总和截图按原文取证；系统覆盖物、输入内容及窗口查询未知不拦截采集。
  截图保留 APP 白名单边界；空业务树采集独立整屏诊断，整屏树不能代替业务断言。
  前台变化后旧业务树失效，不能凭旧树下发动作或制造通过；真机 `input` 输入文字仍不能含空白。
- 控车过程用 `monitor` 观察（状态序列、TOR/接管、车速、故障文字），主观感受用 advisory `visual_review`。
  运动中出现首次失败、超时或用例结束仍未停 → 执行器自动安全停止并单独记录，首次失败保留；报告要求人工接管时立即按上文领取并在原任务处理。
- 点击前要确认控件可用的步骤写 `require_enabled`（例如「开始」置灰表示有故障）：不可用时判阻塞，不点。
- 选择器来自原工程的目标标 `unverified`，原工程没有、按描述推测的标 `hypothesis`：真机校准前含假设目标的用例不能晋级。
  方法见 [exploration-method.md](references/exploration-method.md)。

一般入口/算路取证不要求用户先确认固定园区、车辆故障态或无任务：自行观察，未知就记录未知；
特定故障用例的判据仍只适用于真实成立的场景。条件未知时采用 informal 探索/诊断，不填写虚假的 `--env`，不冒充 TC-QK-214 故障验收。

## 屏幕形态（直板 / 折叠 / 分栏）

- 用例、目标、经验里**不写像素坐标**。点击点每次按当前 UI 树现算（目标可见部分的中心），滑动按可滚动容器的边界现算；`case lint` 会拒绝含坐标的步骤。
- 每次观测记录 `layout`：窗口 px ÷ 像素密度 = vp 宽度，按 `data/layout.json` 分档（sm 窄屏 / md 以上宽屏）。
  直板机不论比例都是窄屏，差异主要是压缩；折叠屏展开是宽屏，折叠后又是窄屏，所以看窗口宽度而不是设备型号。
- 是否左右分栏以 UI 树里实际并排的大容器为准（`layout.panes`）。分栏时状态按栏识别，`page.active` 可能同时有两个状态（如 `my_tab+settings`）。
- 宽屏与窄屏布局不同的目标，用策略上的 `within`（限定容器/分栏）或 `when`（限定形态）表达，不要为某台设备写死区域或坐标。
- 形态阈值（用户估计约 640 vp，ArkUI 默认 600/840 vp）尚未在被测 APP 上确认；确认后只改 `data/layout.json`。

## 何时需要你的判断

| 情况 | 你要做的 |
|---|---|
| `page.state = unknown` | 看该观测的 `screen.png`，描述页面语义；未声明页面用 `--expect-text` 写后置条件；如需纳入状态模型，提议 states.json 签名（需人工评审） |
| 无 UI 树 / 定位失败 | `--select` 只覆盖有 UI 树的页面，地图等自绘区域（XComponent）不在树里。先考虑已有模板；可用 `template-crop` 从观测裁剪模板并提议登记。只有确有把握时才用 `act tap --point x,y --basis "<看到了什么>"`，且执行器仍会按 policy 拦截 |
| 相对 swipe / 像素拖动拒绝 | 普通 `direction/within` 上下滚动不变；唯一可见且scrollable的Scroll/List/Grid可用 `--within id=<容器> --start 0.8,0.5 --end 0.2,0.5 --speed 800`，比例0..1、速度200..40000整数px/s（默认2000）。当前树现算完整窗口与路径，复核遮挡/policy后下发；会话保留相对参数。`--point/--basis/--duration`仍拒绝，历史此类请求不能冒充新手势；XComponent、AVM表面与drag仍待校准。 |
| `target_ambiguous` | 不要挑一个点；`diagnosis.candidates` 列出了各候选，用 `--within` 限定容器/分栏或改用 `id=`/`xpath=` |
| `target_stale` / `foreground_changed` | 观察与下发之间页面变了 / 前台被切走：重新 observe 再决定；触摸/输入时前台是其他应用则停止该动作；可受控 launch/resume 后重新观察 |
| `target_obscured` | 读取诊断的 `blocker`（遮挡节点类型/文字/边界）、`expected` 与 `obs_id`，核对当前树。仅执行当前已登记流程，不因覆盖物名为 SelectOverlay 或看起来透明就穿透触摸检查；未知覆盖物保留阻塞。 |
| 更新弹窗与近黑截图（#64） | 先保留首次 run/obs、树、截图状态、窗口与电源证据，再核对独立截图及现场可见画面。`screenshot=skipped` 只表示调用方本次关闭截图，不表示系统输入窗口抑制取证；两源近黑不能独立证明弹窗与渲染问题同根因。未评审更新弹窗继续阻塞，不自动关闭或升级；需要恢复时另记原异常与恢复后的新运行，不能自动冷启动清掉短信挑战或未知副作用。 |
| `state_indeterminate` / unlock `indeterminate` | 下发前查不到锁屏/前台状态，停止后续动作（此前已下发的动作保留证据，`action_required`）：确认手机状态后重新 observe，不要改用 `--point` 绕过 |
| `target_partially_visible` | 目标被列表裁剪或被底部导航挡住；为目标补 `scroll` 声明，而不是改成点边缘 |
| 只在宽屏/折叠屏上成立的用例 | 在用例上写 `layout_requirements`（如 `{"wide": true}`）；形态不符时判环境阻塞，不判失败 |
| `observation_failed` | 设备连接或查询失败（如 hdc `E000004`），属环境问题；等连接恢复后重跑，不要改用例 |
| 失败归属产品 | 结合证据写缺陷描述：判据条目、预期、实际、观测 ID、截图路径；注明验证级别（离线回放/真机） |
| 探索选路 | 用 `--prefer` 指定优先尝试的文字；预算用尽或无路可走时如实报告覆盖范围 |
| 经验/用例晋级 | 只通过 `experience adopt` / `case promote`；需要评审的类型请用户提供评审人 |

## 常用命令

```powershell
.\vpdtest.ps1 doctor --device hdc:<serial>
.\vpdtest.ps1 login --app qiankun_hm --device hdc:<serial> --authorize account_state
.\vpdtest.ps1 switch-vehicle --app qiankun_hm --device hdc:<serial> --vin-tail 000228 --authorize vehicle_selection
.\vpdtest.ps1 enter-vpd --app qiankun_hm --device hdc:<serial> [--vin-tail 000228 --authorize vehicle_selection]
.\vpdtest.ps1 search-spot --app qiankun_hm --device hdc:<serial> --query <车位名或编号>
.\vpdtest.ps1 start-plan --app qiankun_hm --device hdc:<serial> --mode default_spot
.\vpdtest.ps1 run TC-QK-230 --device hdc:<serial> [--keep-awake 15] [--record-replay]
.\vpdtest.ps1 run TC-QK-242 --device hdc:<serial> --authorize vehicle_selection user_data --data parking_area=<园区> --data spot_title=<车位> --data spot_query=<关键词> --data poi_id=<POI> --data vin_tail=<尾号>
.\vpdtest.ps1 run TC-QK-103 --device hdc:<serial> --env account_state=logged_in --authorize vehicle_motion --supervisor <监护人>
.\vpdtest.ps1 suite biz_k89_map_candidates --device hdc:<serial> [--keep-awake 15] --fail-on failed error blocked
.\vpdtest.ps1 explore --app qiankun_hm --start qk_vpd_home --budget 30 --goal "VPD 首页探索" --device hdc:<serial>
.\vpdtest.ps1 knowledge search 收藏 重命名 --app qiankun_hm --device hdc:<serial>
.\vpdtest.ps1 observe --app qiankun_hm --session s1 --device hdc:<serial>
.\vpdtest.ps1 act tap --select "text=重命名" --side-effect user_data --authorize user_data --app qiankun_hm --session s1 --device hdc:<serial>
.\vpdtest.ps1 act input --select "xpath=//TextInput" --allow-input --text 测试名 --side-effect user_data --authorize user_data --app qiankun_hm --session s1 --device hdc:<serial>
.\vpdtest.ps1 session s1 --goal "验证车位重命名与搜索"   # 同时产出 runs/session-s1/report.md 与 report.html
.\vpdtest.ps1 case from-session --session s1 --new-id <新用例ID> --app qiankun_hm --goal "<目标原文>" [--drop A4=理由]
.\vpdtest.ps1 act tap --target tab_my --expect my_tab --session s1 --device hdc:<serial>
.\vpdtest.ps1 case from-exploration --run <explore-id> --transitions T3 T5 --new-id TC-EXP-001
.\vpdtest.ps1 experience validate <XP-id> --app motor_hm --suite motor_hm_smoke --device <spec1> --device <spec2>
```

离线（无真机）把 `--device` 换成 `replay:motor_hm_base.json`、`replay:qiankun_hm_ready.json` 等回放世界；回放结论只证明协议与闭环，必须在汇报中标注"离线回放"。

## 参考资料（按需读取）

- [contracts.md](references/contracts.md)：观测 / 执行 / 判定三个契约的字段与状态
- [capability-model.md](references/capability-model.md)：动作 → 原子能力 → 状态/流程 → 用例 → 用例集，含贯穿示例
- [workflows.md](references/workflows.md)：回归、探索、单步决策、探索转用例、有人监护控车的完整步骤
- [exploration-method.md](references/exploration-method.md)：探索与沉淀方法论、乾崑知识图、真机校准清单
- [knowledge-rsi.md](references/knowledge-rsi.md)：知识、经验候选、晋级条件、版本与回滚
- [host-integration.md](references/host-integration.md)：宿主 Agent 最小接入契约（含 D4 分级熔断、双态报告与工作台边界）
- [console-monitor.md](references/console-monitor.md)：本机 Console 只读工作台、`verify=delta|full`、关键点截图与中断诊断
- [report-evidence.md](references/report-evidence.md)：`report_model.py` 单源 MD/HTML 同构、步骤树与证据归属
- [asset-readiness.md](references/asset-readiness.md) / [asset-review-quickstart.md](references/asset-review-quickstart.md)：资产就绪度与人工审核快速指引
- [case-templates.md](references/case-templates.md) / [scope-inspection.md](references/scope-inspection.md)：参数母版实例边界与只读 scope 诊断
- [unlock-input-boundary.md](references/unlock-input-boundary.md)：锁屏解锁与 PIN 输入边界
- [vendor-adapter-hypium.md](references/vendor-adapter-hypium.md)：厂商框架伴生接入治理（Hypium 遥测关闭与 `stdout` 洁净红线）
- [repo-reuse.md](references/repo-reuse.md)：与 ghost_VPD 原工程的复用边界
