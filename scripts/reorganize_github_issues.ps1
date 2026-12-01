<#
.SYNOPSIS
Idempotent GitHub Issues reorganization script for amazing-fish/ghost_VPD (Step 1 Evolution).
Defaults to DryRun preview mode; pass -Apply to execute gh CLI mutations.

.EXAMPLE
pwsh scripts/reorganize_github_issues.ps1
pwsh scripts/reorganize_github_issues.ps1 -Apply -Executor "碳基米 (carbon)"
#>
param(
    [switch]$Apply,
    [string]$Repo = "amazing-fish/ghost_VPD",
    [string]$Executor = "氖基米 (neon)"
)

$ErrorActionPreference = "Stop"

function Invoke-GhAction {
    param([string]$Description, [string[]]$GhArgs)
    if (-not $Apply) {
        Write-Host "[DRY-RUN] $Description`n  -> gh $($GhArgs -join ' ')" -ForegroundColor Cyan
        return
    }
    Write-Host "[APPLY] $Description" -ForegroundColor Green
    & gh @GhArgs
    if ($LASTEXITCODE -ne 0) {
        throw "gh command failed for: $Description"
    }
}

# 1. Standardized Labels
$Labels = @(
    @{ Name = "P1-blocker"; Color = "B60205"; Desc = "P1 critical path blocker for regression promotion or core capabilities" },
    @{ Name = "P2-hybrid-gesture"; Color = "D93F0B"; Desc = "Step 2 hybrid canvas/XComponent surface, OCR, or multi-touch gesture gap" },
    @{ Name = "P2-product-ruling"; Color = "FBCA04"; Desc = "Awaiting product behavior ruling or known_failure defect registration" },
    @{ Name = "P3-ops-tooling"; Color = "0E8A16"; Desc = "External notification or auxiliary workflow tooling" },
    @{ Name = "area:qiankun_hm"; Color = "1D76DB"; Desc = "Huawei Qiankun HarmonyOS app targets, states, and VPD cases" },
    @{ Name = "area:motor_hm"; Color = "5319E7"; Desc = "Harmony Intelligent Mobility (motor_hm) targets, login, and cases" },
    @{ Name = "area:policy-review"; Color = "0052CC"; Desc = "Policy guardrails, task authorization, and asset review governance" },
    @{ Name = "area:asset-corpus"; Color = "006B75"; Desc = "Test case readiness, corpus coverage, and oracle confirmation" },
    @{ Name = "status:code-ready-for-smoke"; Color = "2EA44F"; Desc = "Code delivered in Step 1 branch; awaiting real-device smoke verification" },
    @{ Name = "status:needs-human-ruling"; Color = "E99695"; Desc = "Blocked on human oracle sign-off or product specification decision" }
)

foreach ($lbl in $Labels) {
    Invoke-GhAction "Ensure label $($lbl.Name)" @(
        "label", "create", $lbl.Name, "--repo", $Repo,
        "--color", $lbl.Color, "--description", $lbl.Desc, "--force"
    )
}

# 2. Close 10 Resolved / Obsolete / Retired Umbrella Issues
$Closures = @(
    @{ Num = 257; Reason = "completed"; Body = "执行者：$Executor`n`n核验闭环：TC-QK 系列资产写死 bar / app_version 的历史漂移已由 PR #286、#290、#292、#294 移除并在折叠屏真机完成复验，归档关单。" },
    @{ Num = 288; Reason = "completed"; Body = "执行者：$Executor`n`n核验闭环：2.0.4.106 名称结果行双分支策略已在 #308 真机复验 6/6 命中，非横幅 VPD 首页识别已由 PR #306 合入，归档关单。" },
    @{ Num = 308; Reason = "completed"; Body = "执行者：$Executor`n`n核验闭环：同行身份绑定与判据版本扩围已由 PR #313 与 PR #315 合入主干；后续跨园区 2 次重放晋级统一在 #111 跟踪，归档关单。" },
    @{ Num = 309; Reason = "completed"; Body = "执行者：$Executor`n`n核验闭环：工作机 Git HTTPS 407 证书链问题已通过 schannel 配置根治并沉淀文档，归档关单。" },
    @{ Num = 316; Reason = "completed"; Body = "执行者：$Executor`n`n核验闭环：TC-QK-240/244 园区名解耦与宽屏双 Grid 唯一定位已由 PR #318 与 PR #319 合入主干，归档关单。" },
    @{ Num = 237; Reason = "completed"; Body = "执行者：$Executor`n`nStep 1 演进闭环：已将 TC-HM-S01 与 TC-MOTOR-HM-002 中的 validation-device-* 别名恢复为真实设备序列号 hdc:5MT0225B05000904，随 Step 1 PR 闭环关单。" },
    @{ Num = 45;  Reason = "completed"; Body = "执行者：$Executor`n`nStep 1 演进闭环：已删除 review_snapshot.py 及历史引擎快照膨胀、修复 TC-MOTOR-HM-004/005 悬空引用 lint，并在 scripts/run_local_ci.py 新增 --fast 秒级门禁，归档关单。" },
    @{ Num = 118; Reason = "not planned"; Body = "执行者：$Executor`n`n议题收敛：搜索提交与早判缺陷归口至 #322，TC-QK-230 跨园区真机复验与晋级统一合并至 #111 跟踪，避免双单并行。" },
    @{ Num = 65;  Reason = "not planned"; Body = "执行者：$Executor`n`n伞状长单退役：全局资产台账已迁移至仓库受版控文档 docs/ISSUES_MASTER_LEDGER.md；剩余独立待办分别由 #135（K89 晋级）、#111（搜索晋级）、#56（车辆条件提供者）独立跟踪。" },
    @{ Num = 80;  Reason = "not planned"; Body = "执行者：$Executor`n`n伞状长单退役：搜索执行修复归口 #322，数据驱动搜索晋级归口 #111，路点编号与空态产品口径分别归口 #108 与 #109（详见 docs/ISSUES_MASTER_LEDGER.md）。" }
)

function Invoke-GhIdempotentClose {
    param([int]$Num, [string]$Reason, [string]$Body)
    if (-not $Apply) {
        Write-Host "[DRY-RUN] Close #$Num (idempotent: skip if already CLOSED)`n  -> gh issue close $Num --repo $Repo --reason $Reason --comment <body...>" -ForegroundColor Cyan
        return
    }
    $state = (& gh issue view "$Num" --repo $Repo --json state --jq ".state")
    if ($LASTEXITCODE -ne 0) {
        throw "gh issue view failed for #$Num; refusing to close without verifying state"
    }
    if ("$state".Trim() -eq "CLOSED") {
        Write-Host "[SKIP] #$Num is already CLOSED" -ForegroundColor DarkGray
        return
    }
    Invoke-GhAction "Close #$Num" @(
        "issue", "close", "$Num", "--repo", $Repo,
        "--reason", $Reason, "--comment", $Body
    )
}

function Invoke-GhIdempotentComment {
    param([int]$Num, [string]$Marker, [string]$Body)
    $fullBody = "$Body`n`n$Marker"
    if (-not $Apply) {
        Write-Host "[DRY-RUN] Sync Step 1 code status to P1 #$Num (idempotent marker: $Marker)`n  -> gh issue comment $Num --repo $Repo --body <body+marker>" -ForegroundColor Cyan
        return
    }
    $existing = (& gh api "repos/$Repo/issues/$Num/comments" --paginate --jq ".[].body")
    if ($LASTEXITCODE -ne 0) {
        throw "gh comment query failed for #$Num; refusing to post duplicate progress comment"
    }
    if (($existing -join "`n").Contains($Marker)) {
        Write-Host "[SKIP] Progress comment marker $Marker already present on #$Num" -ForegroundColor DarkGray
        return
    }
    Invoke-GhAction "Sync Step 1 code status to P1 #$Num" @(
        "issue", "comment", "$Num", "--repo", $Repo, "--body", $fullBody
    )
}

foreach ($c in $Closures) {
    Invoke-GhIdempotentClose -Num $c.Num -Reason $c.Reason -Body $c.Body
}

# 3. Label & Update Active 16 Issues into Clean P1 / Ruling / P2 / P3 Queues
$ActiveLabels = @(
    @{ Num = 321; Labels = "P1-blocker,area:policy-review,status:code-ready-for-smoke" },
    @{ Num = 322; Labels = "P1-blocker,area:qiankun_hm,status:code-ready-for-smoke" },
    @{ Num = 135; Labels = "P1-blocker,area:asset-corpus,status:code-ready-for-smoke" },
    @{ Num = 56;  Labels = "P1-blocker,area:qiankun_hm,status:code-ready-for-smoke" },
    @{ Num = 247; Labels = "P1-blocker,area:motor_hm,status:code-ready-for-smoke" },
    @{ Num = 64;  Labels = "P1-blocker,area:qiankun_hm,status:code-ready-for-smoke" },
    @{ Num = 111; Labels = "P1-blocker,area:qiankun_hm" },
    @{ Num = 136; Labels = "P1-blocker,area:asset-corpus,status:needs-human-ruling" },
    @{ Num = 108; Labels = "P2-product-ruling,area:qiankun_hm,status:needs-human-ruling" },
    @{ Num = 109; Labels = "P2-product-ruling,area:qiankun_hm,status:needs-human-ruling" },
    @{ Num = 54;  Labels = "P2-hybrid-gesture,area:policy-review" },
    @{ Num = 142; Labels = "P2-hybrid-gesture,area:qiankun_hm" },
    @{ Num = 82;  Labels = "P2-hybrid-gesture,area:qiankun_hm" },
    @{ Num = 134; Labels = "P2-hybrid-gesture,area:qiankun_hm" },
    @{ Num = 58;  Labels = "P2-hybrid-gesture,area:qiankun_hm" },
    @{ Num = 254; Labels = "P3-ops-tooling" }
)

foreach ($item in $ActiveLabels) {
    Invoke-GhAction "Label active #$($item.Num) -> $($item.Labels)" @(
        "issue", "edit", "$($item.Num)", "--repo", $Repo, "--add-label", $item.Labels
    )
}

# 4. Post Idempotent Step 1 Progress Sync Comment on the 5 Code-Ready P1 Blockers
$P1Progress = @(
    @{ Num = 321; Msg = "执行者：$Executor`n`nStep 1 代码已就绪：已在 policy.py 解耦车位动态数据与 task_action_labels、新增 reviewed_task_cards 默认车位卡片结构规则，并更新 qk_default_spot 双版本 XPath。合入后即可在 Mate XT 2.0.4 执行 start-plan 实机冒烟闭环。" },
    @{ Num = 322; Msg = "执行者：$Executor`n`nStep 1 代码已就绪：已在 harmony_hdc.py 注册 enter (2054)、在 search-spot 显式提交检索并采用 4 帧非加载稳态判空、修复 enter-vpd 停留在 VPD 子页误判超时，并上线 search-spot / start-plan CLI 与执行器能力。待工作机实机冒烟签收。" },
    @{ Num = 135; Msg = "执行者：$Executor`n`nStep 1 代码已就绪：已激进移除多维文件哈希连坐与 review_snapshot.py，TC-QK-240/241/243..249 共 9 条历史已审资产已全部恢复为 approved 且 promotion=eligible（stale 归零）；待合入后推进晋级与工作机 2 次重放。" },
    @{ Num = 56;  Msg = "执行者：$Executor`n`nStep 1 进展同步：已在 qiankun_hm 补齐 UI 级 vehicle_fault 条件提供者（qk_vpd_fault_banner / qk_vpd_start_ready），一次性解除 TC-QK-101/214/216/219/227 共 5 条核心资产的静态 lint 阻断；本单剩余范围收敛为实机校准与 vehicle_in_vpd_map 提供者。" },
    @{ Num = 247; Msg = "执行者：$Executor`n`nStep 1 代码已就绪：已将原子登录泛化支持 vpdtest login --app motor_hm，注册 motor_login_* 8 个目标并在 policy.json + login.py 接入「此账号已在其他设备上登录」顶号确认弹窗（account_state）。待工作机 6HQ 真机校准。" }
)

foreach ($p in $P1Progress) {
    $marker = "<!-- vpd-step1-progress-sync:#$($p.Num) -->"
    Invoke-GhIdempotentComment -Num $p.Num -Marker $marker -Body $p.Msg
}

Write-Host "`nDone! Mode: $(if ($Apply) {'APPLIED'} else {'DRY-RUN (pass -Apply to execute)'})" -ForegroundColor Yellow
