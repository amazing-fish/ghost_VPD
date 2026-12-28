# `ghost_VPD v0.4.12` 用户操作与工作机使用手册

> 适用版本：`ghost_VPD v0.4.12`（`__version__ = "0.4.12"`，HarmonyOS 优先；基于真实渲染快照完成控制台体验重整：自动识别 `device_auto_switched` 后的 `run_start`/`suite_start` 标题、套件专属 3 标签与行内展开详情、实读读数与断言汇总去重、折叠投屏自动撑满运行列表、横幅一键归档交接，并保留脱敏无图 HTML 快照导出、`2.0.5.300` 搜索文案适配、单在线手机自动切换与 Stage A 单源报告）
> 面向对象：测试工程师 / 项目负责人（人类决策者）与连接真机的 Windows USB 工作机 Agent。
> 配套深层契约：Agent 执行规则见 [`vpd_skill/SKILL.md`](../vpd_skill/SKILL.md)；审批速查见 [`asset-review-quickstart.md`](../vpd_skill/references/asset-review-quickstart.md)；Console 技术细则见 [`console-monitor.md`](../vpd_skill/references/console-monitor.md)；退出码与宿主接入见 [`host-integration.md`](../vpd_skill/references/host-integration.md)。

---

## 一、默认工作模式：自然语言定目标，控制台看结果

`ghost_VPD v0.4.12` 区分**日常测试使用态**与**研发验收态**：日常使用只需向工作机 Agent 说一句话，Agent 核对设备并给出精简确认卡（若仅一台手机在线，工具会自动切换并记录 `device_switch`），完成后打开控制台（`vpdtest console`，默认不加 `--view-only`）直接查看最新结果与单页图文报告：

| 角色 | 负责什么 | 不需要做什么 |
|---|---|---|
| **人类（你）** | ① 一次性配好本机凭据/设备；② 给工作机发一句话任务（回归 / 探索 / 验收 / 查状态）；③ 确认任务卡，只在退出码 `2`（短信验证码、安全码、锁屏/异常弹窗接管）或审核新用例/产品判据、`user_data` 重命名收藏时拍板 | 不必手工逐条敲 `vpdtest` 命令、不必肉眼翻长 JSON 日志、不必手工整理结果表 |
| **Windows USB 工作机 Agent** | 同步固定目录 → 自检设备 → 出精简确认卡 → 执行 `vpdtest` 回归/原子能力/探索 → 提示/启动控制台展示结果（研发验收模式下再输出完整纯文本证据表） | 不得绕过 `vpdtest` 裸写 `hdc`/`uitest` 点击脚本、不得虚构通过、不得静默修改收藏（`user_data`）、不得上传本地截图或密钥 |
| **云端 Agent / 仓库维护** | 代码修复、架构棘轮与离线 CI、PR 双审合入、里程碑治理与版本发布 | 无本地 USB 真机接入，真机实测结论一律以工作机回执为准 |

### 常用“一句话口令”示例（直接发给已挂载 Skill 的工作机 Agent）

- **日常回归（14 条）**：“帮我用在线手机测一下尾号 `<VIN_TAIL>` 的乾崑日常回归，跑完打开控制台让我看结果。”
- **全量回归（20 条）**：“用尾号 `<VIN_TAIL>` 跑一遍 `v04_qiankun_full`，跑完打开控制台展示汇总和异常项。”
- **探索新功能 / 重名核验**：“帮我探索‘<你的自然语言测试目标>’，遇到重名元素先自主选一条核验并如实说明，不要改我的收藏名称。”
- **交接与排障**：“检查设备解锁守卫状态和本地 Console 交接队列，汇总所有待我人工介入的事件 ID 与原因。”

---

## 二、Windows 工作机固定目录部署与升级到 `v0.4.6`

**固定目录约定**：正式使用推荐固定无日期路径 **`C:\work\ghost_VPD`**（直接跟踪 `main` 分支），Skill 联接 `%USERPROFILE%\.dsh\skills\vpd-app-test`（或 `.claude\skills\vpd-app-test`）指向 `C:\work\ghost_VPD\vpd_skill`；升级只需 `git pull --ff-only`，无需再建带日期的临时目录。

**前置要求**：Windows PowerShell 5.1 / 7+、Python `3.12.x`、`hdc` 已加入 `PATH`、HarmonyOS 真机开启开发者模式并已授权 USB 调试。

```powershell
# 1. 拉取并升级到 v0.4.6（固定仓库根目录 C:\work\ghost_VPD）
git fetch origin --tags
git checkout main
git pull --ff-only origin main
git status --short   # 确认工作区洁净

# 2. 进入 vpd_skill 安装固定依赖并挂载 SKILL.md 给工作机 Agent（默认 Claude Code 路径）
cd vpd_skill
.\install.ps1 -LinkSkill
# 如需指定 Python 3.12、内网源或其他宿主技能目录：
# .\install.ps1 -LinkSkill -Python D:\Tool\Python312\python.exe -IndexUrl https://<mirror>/simple -SkillDir <宿主技能目录>\vpd-app-test

# 3. 核对执行器版本
.venv\Scripts\python.exe -c "import vpdtest; print(vpdtest.__version__)"   # 应输出 0.4.6

# 4. （可选）高帧率 Console 投屏依赖（不写入 requirements.txt；未装时自动回退 ~1.5fps snapshot_display）
.venv\Scripts\python.exe -m pip install hmdriver2==1.4.3
```

### 配置本地设备与外置凭据（绝不提交入库）

复制 [`vpd_skill/config.example.json`](../vpd_skill/config.example.json) 为 `vpd_skill/config.local.json`（已 gitignore）：

```json
{
  "device": "hdc:<你的设备序列号>",
  "app": "qiankun_hm",
  "unlock_secrets": {
    "hdc:<你的设备序列号>": "LOCK_PIN_TEST"
  },
  "secrets": {
    "LOCK_PIN_TEST": "<锁屏PIN>",
    "QIANKUN_PHONE": "<乾崑账号>",
    "QIANKUN_PASSWORD": "<乾崑密码>"
  }
}
```

- 也可不落盘，仅在当前 PowerShell 会话设置环境变量：`$env:VPD_SECRET_QIANKUN_PHONE = '...'`、`$env:VPD_SECRET_QIANKUN_PASSWORD = '...'`。
- 命令行 `--device hdc:<serial>` 优先级高于 `config.local.json`；未提供设备时命令明确报退出码 `3`，绝不静默跑离线回放。

---

## 三、工作机如何执行 `v0.4.4` 交付验收

建议直接把验收交由工作机 Agent 自动执行并回报结果，人类只需核对以下两层验收标准：

### 1. 基础环境与收口修复必验（约 3 分钟，任意在线真机均可）

```powershell
hdc list targets
.\vpdtest.ps1 doctor --app qiankun_hm --device hdc:<SERIAL>
.\vpdtest.ps1 unlock --status --device hdc:<SERIAL>
.\vpdtest.ps1 case readiness
.\vpdtest.ps1 console --no-device --duration 20
```

- **通过标准**：
  1. `vpdtest.__version__ == "0.4.4"`，`case readiness` 报告 `52/52 present`、`0` 分析/检查错误、全库正式回归 `22`（乾崑业务回归 `20/32`）；
  2. `doctor` 显示设备在线、锁屏状态可读、目标包版本可识别；
  3. `unlock --status` 退出码 `0`、只读返回守卫状态、不触碰设备；
  4. 启动 `console --no-device` 后，用终端输出 URL 中 `?token=...` 作为 `X-VPD-Token` 请求头访问 `http://127.0.0.1:<PORT>/api/handoffs`，确认历史/新建的原子命令目录（`switch_vehicle-*`、`unlock-*`、`login-*` 等）均为 `source_missing=false` 且含真实标题与原因。

### 2. 业务交付真机验收（乾崑真机即可，支持折叠屏展开态自动登录与「数字钥匙开通邀请」自动取消）

```powershell
# 单命令跑通 v0.4.4 乾崑 20 条全量回归套件（全部自发现，只需 --data vin_tail）
.\vpdtest.ps1 suite v04_qiankun_full --device hdc:<SERIAL> --keep-awake 15 --authorize vehicle_selection --data vin_tail=<VIN_TAIL>

# 核验 B1 经验候选隔离：源码仓库保持洁净
git status --short

# 核验 Console 真机常亮覆盖与退出恢复（先复位原超时，注意 console 不传 --app）
hdc -t <SERIAL> shell power-shell timeout -r
.\vpdtest.ps1 console --device hdc:<SERIAL> --keep-awake 15 --duration 30
```

- **通过标准**：
  1. `v04_qiankun_full` 按序跑完 **20 条**用例（19 条自动分派 `vin_tail`，`TC-QK-230-SPOT-NAME` 不接收多余参数；`TC-QK-251/255/256/257/258/230` 同轮从首页自发现楼层、车位与路点，不再需要手传场地或 `poi_id`），所有子用例集中归档在 `runs/<suite_id>/cases/<01_CASE_ID>/`（不再散落在顶层 `runs/run-*`），产出单页离线可筛选 `runs/<suite_id>/report.html`（异常默认展开、内嵌审阅卡/实读/断言/截图）与 `report.md`；命中收藏点无法打开可编辑面板（「编辑」）时按 `K-QK-FAV-001` 明确判 `failed / product`；
  2. 若某个自定义套件中仅部分用例缺少专有 `--data` 参数，缺参用例会单独隔离记为 `blocked / environment`（不调用设备、不触发 D4 熔断），其余参数齐备的用例正常执行；但拼错参数名、非法值或全部需参用例均缺参数时仍以退出码 `3` 提前拦截；
  3. 若现场未登录，`vpd_ready` 自动按基础策略完成登录（无需额外 `--authorize account_state`）；若切车/进入爱车页/进 VPD 时弹出「数字钥匙开通邀请」或「数字车钥匙开通邀请」，自动点「取消」关闭（严禁碰「开通」）；
  4. 若现场车辆位于不支持泊车代驾的停车场，自动归类为 `verdict=blocked` + `attribution=environment`（非 `tool / target_unresolved`，不误触退出码 `2` 或连续工具熔断）；
  5. 执行完毕 `git status --short` 为空（`vpd_skill/data/experience/` 无脏改动）；
  6. Console 运行期间 `keep_awake.applied=true`，退出后 `restored=true` 恢复原系统熄屏超时。

### 3. `v0.4.4` 已知限制（不阻断验收，已在 `v0.5.0` 与 Backlog 跟踪）

- **乾崑 `v0.5.0` 待收口项**：`#377` / `#344` 真机冒烟验关与 `E2` 真实不支持 VPD 停车场命中复验；`TC-QK-242` v7（`user_data` 标签写回与恢复）与 `#136` 下一批业务扩面；画面层 OCR `#347` 与气泡/停泊中卡片识别 `#346`；精简 `PR-W3`（Console 鉴权交接认领/解决）以及本地报告信息密度/结构精简重构。
- **鸿蒙智行 `v0.5.0` 待收口项**：`#402` `motor_hm` 未登录态 `settings` 签名与 `3.0.4.241` 已登录冒烟、`#247/#332/#333` 登录闭环。
- **外部产品缺陷观察（非阻塞）**：[`#413`](https://github.com/amazing-fish/ghost_VPD/issues/413)（乾崑 `2.0.5.200` 自车态退出后重进 VPD 地图，`overview_btn` 错显「回自车」）。
- **已于 `v0.4.1–v0.4.4` 修复关闭的历史限制**：`HOP-AL00` 展开态登录/城市/搜索 `Scroll` 裁切、`account_state` 默认自动登录、「数字钥匙开通邀请」自动点「取消」、Wave 1 `TC-QK-250~258` 晋级（乾崑业务回归达 **`20/32`**）、`v04_qiankun_full` 全部 20 条去场地参数/`poi_id` 自发现与套件缺参单条隔离。

---

## 四、正式日常使用：四大高频场景与命令速查

> 约定：以下命令均在 `vpd_skill` 目录执行；使用 `.\vpdtest.ps1`（等价于 `.venv\Scripts\python.exe -m vpdtest`）。**特别注意**：`suite`、`run`、`console`、`unlock`、`handoff` **均不接受 `--app` 参数**（传入会返回退出码 `3` `UsageError`）；只有 `doctor`、`login`、`switch-vehicle`、`enter-vpd`、`search-spot`、`start-plan`、`observe`、`act` 等单命令接受 `--app`。

### 场景 A：一键批量回归与单条复测

```powershell
# 1. 乾崑 v0.4.4 日常回归套件（14 条，只需车辆尾号 --data vin_tail）
.\vpdtest.ps1 suite v04_qiankun_regression --device hdc:<SERIAL> --keep-awake 15 --authorize vehicle_selection --data vin_tail=<VIN_TAIL> --fail-on failed error

# 2. 乾崑 v0.4.4 全量正式回归套件（20 条全部自发现，只需 --data vin_tail）
.\vpdtest.ps1 suite v04_qiankun_full --device hdc:<SERIAL> --keep-awake 15 --authorize vehicle_selection --data vin_tail=<VIN_TAIL> --fail-on failed error

# 3. 单条复测任意回归用例
.\vpdtest.ps1 run TC-QK-250 --device hdc:<SERIAL> --keep-awake 15 --authorize vehicle_selection --data vin_tail=<VIN_TAIL>

# 4. 乾崑收藏车位/路点回归（v7 已自发现，只需 --data vin_tail）
.\vpdtest.ps1 run TC-QK-230 --device hdc:<SERIAL> --keep-awake 15 --authorize vehicle_selection --data vin_tail=<VIN_TAIL>

# 5. 鸿蒙智行底层框架冒烟（已登录态下验证执行器、双帧校准与选中态）
.\vpdtest.ps1 suite cap_framework_smoke --device hdc:<SERIAL> --keep-awake 15

# 6. 按需采集定位/等待经验候选（默认关闭；加 --propose 仅写入 gitignore 的 runs/.experience-candidates/<app>/）
.\vpdtest.ps1 run TC-QK-240 --device hdc:<SERIAL> --authorize vehicle_selection --data vin_tail=<VIN_TAIL> --propose
```

- **查阅报告**：打开 `runs/<run_id或suite_id>/report.html`（顶部含默认展开的「用例审阅卡（前提 / 步骤 / 预期）」与关键点截图，零外链离线查看）或 `report.md`；未捕获崩溃另查 `diagnostic_report.html`。
- **经验采纳**：仅当你需要固化候选用以优化定位/等待时，才执行 `.\vpdtest.ps1 experience validate` → `experience adopt`（或 `experience rollback` 回滚），平时源码树零污染。

### 场景 B：单命令原子能力（快速登录 / 切车 / 进 VPD / 搜车位 / 算路）

```powershell
.\vpdtest.ps1 login --app qiankun_hm --device hdc:<SERIAL>
.\vpdtest.ps1 switch-vehicle --app qiankun_hm --device hdc:<SERIAL> --vin-tail <VIN_TAIL> --authorize vehicle_selection
.\vpdtest.ps1 enter-vpd --app qiankun_hm --device hdc:<SERIAL> --vin-tail <VIN_TAIL> --authorize vehicle_selection --ensure-home
.\vpdtest.ps1 search-spot --app qiankun_hm --device hdc:<SERIAL> --query <车位号或名称>
.\vpdtest.ps1 start-plan --app qiankun_hm --device hdc:<SERIAL>   # 仅算路，绝不点激活控车
```

### 场景 C：目标驱动探索 → 用例固化 → 审批晋级

将自然语言测试目标直接交给挂载了 [`vpd_skill/SKILL.md`](../vpd_skill/SKILL.md) 的工作机 Agent，标准流转顺序：
1. `knowledge search` 检索已有判据与操作经验；
2. `observe` / `act --session <name>` 或 `explore` 在安全边界内探索；
3. `case from-session` 生成草稿 → `case lint` 检查结构 → `case review-route` 分流；
4. 人类审阅具体证据并签核 `knowledge confirm` / `case approve` 后，可选两条路径晋级 `regression`：
   - **轻量人工看图直通（推荐）**：审阅 `report.html` 顶部「前提 / 步骤 / 预期」与真机截图无误后，执行 `.\vpdtest.ps1 case promote <CASE_ID> --to regression --human-verified --reviewer <姓名> --basis "<run_id> 人工核对通过"`（免 2× 重放与 `replays` 大字段）；
   - **标准 2× 重放**：经两次真机 `--record-replay` 晋级 `replay_verified` → `regression`。


### 场景 D：本机 Console 监控与人工交接处置

```powershell
# 带设备投屏 + 进度监控 + 只读交接队列（自动常亮并在退出时恢复原熄屏时间）
.\vpdtest.ps1 console --device hdc:<SERIAL> --keep-awake 15

# 只读浏览历史 runs/ 与报告，不连接手机
.\vpdtest.ps1 console --no-device
```

- 浏览器打开终端输出的 `http://127.0.0.1:<PORT>/?token=...`（页面读取后自动通过 `history.replaceState` 清除地址栏 token）。
- 当命令行退出码为 `2` 或套件报告出现「熔断与人工交接摘要」时：
  1. 复制报告中的完整 64 位 `event_id`；
  2. 查询/领取防重复处理：`.\vpdtest.ps1 handoff <event_id>` → `.\vpdtest.ps1 handoff <event_id> --claim`（仅 `claim=acquired` 表示首次领取）；
  3. 如解锁意外中断导致守卫卡住：先 `.\vpdtest.ps1 unlock --status --device hdc:<SERIAL>` 确认，人工核对手机状态后再 `.\vpdtest.ps1 unlock --clear-guard --device hdc:<SERIAL>` 清理守卫文件。

---

## 五、VPD 控制台操作说明（投屏 / 结果总览 / 待人工交接处理）

### 1. 启动方式（默认可交互操作）

```powershell
# 日常推荐：带手机投屏、可点击滑动处理弹窗/验证码、结果总览与交接队列
.\vpdtest.ps1 console --device hdc:<SERIAL> --keep-awake 15

# 仅在需要只读查看历史、禁止误触手机时才加 --view-only 或 --no-device
.\vpdtest.ps1 console --no-device
```

### 2. 页面分区与 1 分钟操作指引

- **顶部状态栏与交接横幅**：显示当前设备、画面来源、帧率、操作模式（「可操作」/「只看」），以及快捷入口：**`待人工交接 N`**、**`导出无图快照 (HTML)`**（一键下载不含图片、脚本与令牌的当前页面脱敏 HTML）与 **`使用说明`**。有待处理交接时，橙色横幅直接提供 **`查看并处理交接队列`** 与 **`一键归档全部`**。
- **左栏（可折叠投屏 + 运行记录）**：
  - 上方为实时手机投屏（点 **`收起投屏`** 后，运行记录列表会自动拉高铺满左栏；若顶部显示「只看」，重启时去掉 `--view-only` 即可直接点击、滑动、输入文字）；
  - 下方为运行记录列表，默认隐藏控制台会话（`console-*`）噪声并自动选中最新测试记录（自动切换设备后单用例也能正常显示用例名与进度条）；如需查看控制台会话点 **`含控制台会话`**，需要翻老记录点 **`全部历史`**。
- **右栏（结果总览优先）**：
  - 顶部直接显示当前选中运行的标题、结论徽标与运行 ID；套件视图精简为 **`总览与用例表` / `关键点截图 (N)` / `事件尾行`** 3 个标签；
  - 4 张 KPI 卡片以中文可读时长与保活文案汇总**套件总评、通过数、异常/阻断数、耗时与保活**；
  - 用例表支持筛选「全部 / 仅看异常 / 通过」、按需隐藏空 `归因` 列、自动回填实测读数或断言汇总，并可点每行 **`详情 ▸`** 原地展开目标、读数、断言与截图；蓝色主按钮 **`打开离线报告`** 可查看带完整审阅卡与原图的单页 HTML 报告；
  - 本地留存红线说明下沉到工作台底部脚注，底层 JSON / 实时事件流默认收起在 **`原始运行记录与实时事件流（排障用）`** 折叠区。

### 3. 「待人工交接」怎么处理（以常见的 3 条待办为例）

当顶部提示 `待人工交接 3` 时，它汇总的是**工作区里还没标为已处理的历史/当前交接事件**（例如：早间锁屏 PIN 被拒、或套件因滚动未触底被阻断）：

1. 点顶部 **`待人工交接`**（或橙色横幅上的 **`查看并处理交接队列`**）展开队列面板；
2. 每张卡片直显中文状态标签（`待处理` / `已领取 · 待收尾` / `已归档`）、标题、发生时间、关联运行 ID 与中文原因；
3. 点 **`查看关联运行`**，右侧会直接切到该次运行的截图与结果总览，确认现场问题是否已解决；
4. 历史已结束的运行**不会**因点击按钮自动重跑——核对后按实际点击：
   - 已修复或已手动处理完（如已手动解锁手机）→ 点蓝色 **`✓ 已解决`**；
   - 只是已知道的旧记录、准备归档消红点 → 点 **`已知晓（归档）`**；
   - 要一次清掉多条旧提醒 → 点队列右上角 **`一键全部标为已知晓`**；
   - 需填写处理人/备注或选其他状态 → 展开卡片底部的 **`更多选项（自定义状态 / 备注）`**（也可复制完整 64 位事件 ID 供命令行对账）。

---

## 六、退出码、结论词典与排障速查

### 1. CLI 退出码

| 退出码 | 含义 | 工作机 / 人类动作 |
|---|---|---|
| `0` | 命令正常结束（**不等于用例通过**） | 读取 JSON 中的 `verdict` / `results` |
| `1` | 命中 `--fail-on` 指定结论 | 按失败/异常分支排查 |
| `2` | `action_required`（需要现场人工介入） | 按 64 位 `event_id` 接管现场（短信/安全码/解锁/异常弹窗），切勿盲目重试 |
| `3` | 参数或工具错误（如误给 `suite`/`console`/`unlock` 传 `--app`、缺少 `--data`、参数拼错） | 按错误 `message` 修正命令后重跑 |
| `130` | `KeyboardInterrupt` 手动中断 | 先核对现场状态与 `diagnostic_report.html` |

### 2. 六类结论与归属速查

| `verdict` | 常见 `attribution` | 人话含义 |
|---|---|---|
| `passed` | `product` | 全部确认判据与步骤证据成立，业务通过 |
| `failed` | `product` | 违反已确认产品判据（真缺陷候选） |
| `blocked` | `environment` | 现场环境前置不满足（锁屏、未授权、未登录、当前停车场不支持 VPD 等） |
| `blocked` | `tool` | 定位或导航未命中（如页面结构变化、按钮未露出 `partially_visible`） |
| `pending` | `requirement_unclear` | 判据未确认、不适用当前形态或缺少独立条件证据，拒绝瞎判 |
| `error` | `tool` / `environment` | 采集、派发或进程执行出错（检查 `execution.errors`） |
| `not_applicable` | — | 全部断言因门禁条件不涉及（不计通过也不计失败） |

### 3. 常见现场问题速查

- **误传 `--app` 报 `UsageError`（exit 3）**：`suite`、`run`、`console`、`unlock` 不接受 `--app`（用例自带 `app` 字段，Console 按工作区运行）。
- **套件 `suite --data` 还没连手机就报错（exit 3）**：这是 `E1` 前置 fail-closed 拦截，检查是否拼错键名（如 `vin_tial`）或重复传了同一键。
- **提示「本停车场暂不支持泊车代驾辅助」**：`v0.4.0`（`E2`）已自动归类为 `blocked / environment`，换到支持 VPD 停车场的车辆尾号即可。
- **Console 画面约 1.5fps**：未安装可选 `hmdriver2==1.4.3`，属于正常的 `snapshot_display` 回退模式；需流畅帧流按第二节补装即可。
- **调用 `/api/handoffs` 返回 401**：必须携带请求头 `X-VPD-Token`（取自启动 URL 的 `?token=...`，切勿写入汇报文本）。

---

## 七、工作机汇报模板与安全红线

### 工作机标准纯文本汇报模板（推荐工作机每次任务后统一输出）

1. **一句话结论**：本次任务是否通过、可否进入下一步；
2. **基线信息**：仓库 `HEAD`、`vpdtest.__version__`、设备脱敏标识/机型/系统版本、目标 APP 版本；
3. **执行结果表**：`序号 | 用例/命令 | run_id / suite_id | verdict / attribution | 关键实读或失败阶段`；
4. **本地洁净与交接摘要**：`git status --short` 是否为空、是否产生退出码 `2` 或 64 位 `event_id`、本机报告路径（仅写路径，不上传文件）；
5. **未核验盲区（`【未核验】`）**：未跑到的项写明客观原因与最少需人工补齐的前置动作。

### 四条不可突破的安全红线

1. **严禁上传图片与含图报告**：`runs/` 下的 `screen.png` 与内联图片的 `report.html` 仅限本机离线查看，严禁上传 GitHub Issue/PR，亦严禁与 `report-for-human@v2.1.0` 汇报混用。
2. **严禁泄露凭据与令牌**：绝不在 Issue、聊天或日志中输出 `VPD_SECRET_*`、`config.local.json` 原文、账号密码、锁屏 PIN 或 Console 的 `X-VPD-Token`。
3. **严禁伪造结论或绕过安全护栏**：不得为了凑 `passed` 删步骤、改未确认判据、跳过 `Dispatcher`/`policy`、或在 `partially_visible` / `action_required` 时盲点坐标。
4. **车辆解耦原则**：永远不在源码或新回归用例中硬编码具体车型、VIN 尾号、园区或车位名，一律在执行时通过 `--data` / `--vin-tail` 注入。
