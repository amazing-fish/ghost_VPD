#!/usr/bin/env bash
# Idempotent GitHub Issues reorganization script for amazing-fish/ghost_VPD (Step 1 Evolution).
# Usage:
#   bash scripts/reorganize_github_issues.sh              # Dry-run preview
#   bash scripts/reorganize_github_issues.sh --apply      # Execute via gh CLI
set -euo pipefail

APPLY=0
REPO="amazing-fish/ghost_VPD"
EXECUTOR="${VPD_EXECUTOR:-氖基米 (neon)}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --apply) APPLY=1; shift ;;
    --repo) REPO="$2"; shift 2 ;;
    --executor) EXECUTOR="$2"; shift 2 ;;
    *) echo "Unknown arg: $1" >&2; exit 1 ;;
  esac
done

run_gh() {
  local desc="$1"; shift
  if [[ "$APPLY" -eq 0 ]]; then
    echo "[DRY-RUN] $desc"
    echo "  -> gh $*"
  else
    echo "[APPLY] $desc"
    gh "$@"
  fi
}

# 1. Labels
run_gh "Label P1-blocker" label create "P1-blocker" --repo "$REPO" --color "B60205" --description "P1 critical path blocker" --force
run_gh "Label P2-hybrid-gesture" label create "P2-hybrid-gesture" --repo "$REPO" --color "D93F0B" --description "Step 2 hybrid surface/OCR/gesture gap" --force
run_gh "Label P2-product-ruling" label create "P2-product-ruling" --repo "$REPO" --color "FBCA04" --description "Awaiting product ruling or defect ref" --force
run_gh "Label P3-ops-tooling" label create "P3-ops-tooling" --repo "$REPO" --color "0E8A16" --description "External notification or workflow tooling" --force
run_gh "Label area:qiankun_hm" label create "area:qiankun_hm" --repo "$REPO" --color "1D76DB" --description "Huawei Qiankun HarmonyOS app" --force
run_gh "Label area:motor_hm" label create "area:motor_hm" --repo "$REPO" --color "5319E7" --description "Harmony Intelligent Mobility app" --force
run_gh "Label area:policy-review" label create "area:policy-review" --repo "$REPO" --color "0052CC" --description "Policy & review governance" --force
run_gh "Label area:asset-corpus" label create "area:asset-corpus" --repo "$REPO" --color "006B75" --description "Case readiness & oracle corpus" --force
run_gh "Label status:code-ready-for-smoke" label create "status:code-ready-for-smoke" --repo "$REPO" --color "2EA44F" --description "Step 1 code ready for smoke test" --force
run_gh "Label status:needs-human-ruling" label create "status:needs-human-ruling" --repo "$REPO" --color "E99695" --description "Blocked on human/product decision" --force

close_if_open() {
  local num="$1" reason="$2" comment="$3"
  if [[ "$APPLY" -eq 0 ]]; then
    run_gh "Close #$num (skip if already CLOSED)" issue close "$num" --repo "$REPO" --reason "$reason" --comment "$comment"
    return
  fi
  local state
  state="$(gh issue view "$num" --repo "$REPO" --json state --jq '.state')"
  if [[ "$state" == "CLOSED" ]]; then
    echo "[SKIP] #$num is already CLOSED"
    return
  fi
  run_gh "Close #$num" issue close "$num" --repo "$REPO" --reason "$reason" --comment "$comment"
}

sync_progress_comment() {
  local num="$1" body="$2"
  local marker="<!-- vpd-step1-progress-sync:#${num} -->"
  local full_body="${body}"$'\n\n'"${marker}"
  if [[ "$APPLY" -eq 0 ]]; then
    run_gh "Sync Step 1 progress to P1 #$num (marker: $marker)" issue comment "$num" --repo "$REPO" --body "$full_body"
    return
  fi
  local existing
  existing="$(gh api "repos/${REPO}/issues/${num}/comments" --paginate --jq '.[].body')"
  if grep -Fq "$marker" <<<"$existing"; then
    echo "[SKIP] Progress comment marker ${marker} already present on #${num}"
    return
  fi
  run_gh "Sync Step 1 progress to P1 #$num" issue comment "$num" --repo "$REPO" --body "$full_body"
}

# 2. Close 10 obsolete/resolved/umbrella issues (idempotent)
close_if_open 257 "completed" "执行者：${EXECUTOR} — 已由 PR #286/#290/#292/#294 移除硬编码并完成折叠屏实机复验，归档关单。"
close_if_open 288 "completed" "执行者：${EXECUTOR} — 2.0.4.106 名称结果行双分支已在 #308 实机验证命中，非横幅首页已由 PR #306 合入，归档关单。"
close_if_open 308 "completed" "执行者：${EXECUTOR} — 同行身份绑定与判据扩围已由 PR #313 与 PR #315 合入；后续真机晋级归口 #111，归档关单。"
close_if_open 309 "completed" "执行者：${EXECUTOR} — 工作机 schannel TLS 配置已生效并沉淀文档，归档关单。"
close_if_open 316 "completed" "执行者：${EXECUTOR} — 240/244 园区名解耦与双 Grid 唯一定位已由 PR #318/#319 合入，归档关单。"
close_if_open 237 "completed" "执行者：${EXECUTOR} — Step 1 Commit 2 已恢复真实设备序列号 hdc:5MT0225B05000904，随 PR 闭环关单。"
close_if_open 45  "completed" "执行者：${EXECUTOR} — Step 1 已移除 review_snapshot.py 膨胀、修复 004/005 悬空引用并落地 run_local_ci.py --fast 秒级门禁，归档关单。"
close_if_open 118 "not planned" "执行者：${EXECUTOR} — 搜索执行修复归口 #322，跨园区重放晋级合并至 #111 统一跟踪。"
close_if_open 65  "not planned" "执行者：${EXECUTOR} — 伞状长单退役，全局台账迁移至 docs/ISSUES_MASTER_LEDGER.md，剩余事项由 #135/#111/#56 独立跟踪。"
close_if_open 80  "not planned" "执行者：${EXECUTOR} — 伞状长单退役，分别归口至 #322、#111、#108、#109（详见 docs/ISSUES_MASTER_LEDGER.md）。"

# 3. Label active 16 issues
for pair in \
  "321:P1-blocker,area:policy-review,status:code-ready-for-smoke" \
  "322:P1-blocker,area:qiankun_hm,status:code-ready-for-smoke" \
  "135:P1-blocker,area:asset-corpus,status:code-ready-for-smoke" \
  "56:P1-blocker,area:qiankun_hm,status:code-ready-for-smoke" \
  "247:P1-blocker,area:motor_hm,status:code-ready-for-smoke" \
  "64:P1-blocker,area:qiankun_hm,status:code-ready-for-smoke" \
  "111:P1-blocker,area:qiankun_hm" \
  "136:P1-blocker,area:asset-corpus,status:needs-human-ruling" \
  "108:P2-product-ruling,area:qiankun_hm,status:needs-human-ruling" \
  "109:P2-product-ruling,area:qiankun_hm,status:needs-human-ruling" \
  "54:P2-hybrid-gesture,area:policy-review" \
  "142:P2-hybrid-gesture,area:qiankun_hm" \
  "82:P2-hybrid-gesture,area:qiankun_hm" \
  "134:P2-hybrid-gesture,area:qiankun_hm" \
  "58:P2-hybrid-gesture,area:qiankun_hm" \
  "254:P3-ops-tooling"; do
  num="${pair%%:*}"
  lbls="${pair#*:}"
  run_gh "Label #$num" issue edit "$num" --repo "$REPO" --add-label "$lbls"
done

# 4. Post idempotent Step 1 progress sync comments on the 5 code-ready P1 blockers
sync_progress_comment 321 "执行者：${EXECUTOR}

Step 1 代码已就绪：已在 policy.py 解耦车位动态数据与 task_action_labels、新增 reviewed_task_cards 默认车位卡片结构规则，并更新 qk_default_spot 双版本 XPath。合入后即可在 Mate XT 2.0.4 执行 start-plan 实机冒烟闭环。"
sync_progress_comment 322 "执行者：${EXECUTOR}

Step 1 代码已就绪：已在 harmony_hdc.py 注册 enter (2054)、在 search-spot 显式提交检索并采用 4 帧非加载稳态判空、修复 enter-vpd 停留在 VPD 子页误判超时，并上线 search-spot / start-plan CLI 与执行器能力。待工作机实机冒烟签收。"
sync_progress_comment 135 "执行者：${EXECUTOR}

Step 1 代码已就绪：已激进移除多维文件哈希连坐与 review_snapshot.py，TC-QK-240/241/243..249 共 9 条历史已审资产已全部恢复为 approved 且 promotion=eligible（stale 归零）；待合入后推进晋级与工作机 2 次重放。"
sync_progress_comment 56 "执行者：${EXECUTOR}

Step 1 进展同步：已在 qiankun_hm 补齐 UI 级 vehicle_fault 条件提供者（qk_vpd_fault_banner / qk_vpd_start_ready），一次性解除 TC-QK-101/214/216/219/227 共 5 条核心资产的静态 lint 阻断；本单剩余范围收敛为实机校准与 vehicle_in_vpd_map 提供者。"
sync_progress_comment 247 "执行者：${EXECUTOR}

Step 1 代码已就绪：已将原子登录泛化支持 vpdtest login --app motor_hm，注册 motor_login_* 8 个目标并在 policy.json + login.py 接入「此账号已在其他设备上登录」顶号确认弹窗（account_state）。待工作机 6HQ 真机校准。"

echo "Completed! (APPLY=$APPLY)"
