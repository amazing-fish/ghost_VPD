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

# 2. Close 10 obsolete/resolved/umbrella issues
run_gh "Close #257" issue close 257 --repo "$REPO" --reason completed --comment "执行者：${EXECUTOR} — 已由 PR #286/#290/#292/#294 移除硬编码并完成折叠屏实机复验，归档关单。"
run_gh "Close #288" issue close 288 --repo "$REPO" --reason completed --comment "执行者：${EXECUTOR} — 2.0.4.106 名称结果行双分支已在 #308 实机验证命中，非横幅首页已由 PR #306 合入，归档关单。"
run_gh "Close #308" issue close 308 --repo "$REPO" --reason completed --comment "执行者：${EXECUTOR} — 同行身份绑定与判据扩围已由 PR #313 与 PR #315 合入；后续真机晋级归口 #111，归档关单。"
run_gh "Close #309" issue close 309 --repo "$REPO" --reason completed --comment "执行者：${EXECUTOR} — 工作机 schannel TLS 配置已生效并沉淀文档，归档关单。"
run_gh "Close #316" issue close 316 --repo "$REPO" --reason completed --comment "执行者：${EXECUTOR} — 240/244 园区名解耦与双 Grid 唯一定位已由 PR #318/#319 合入，归档关单。"
run_gh "Close #237" issue close 237 --repo "$REPO" --reason completed --comment "执行者：${EXECUTOR} — Step 1 Commit 2 已恢复真实设备序列号 hdc:5MT0225B05000904，随 PR 闭环关单。"
run_gh "Close #45"  issue close 45  --repo "$REPO" --reason completed --comment "执行者：${EXECUTOR} — Step 1 已移除 review_snapshot.py 膨胀、修复 004/005 悬空引用并落地 run_local_ci.py --fast 秒级门禁，归档关单。"
run_gh "Close #118" issue close 118 --repo "$REPO" --reason "not planned" --comment "执行者：${EXECUTOR} — 搜索执行修复归口 #322，跨园区重放晋级合并至 #111 统一跟踪。"
run_gh "Close #65"  issue close 65  --repo "$REPO" --reason "not planned" --comment "执行者：${EXECUTOR} — 伞状长单退役，全局台账迁移至 docs/ISSUES_MASTER_LEDGER.md，剩余事项由 #135/#111/#56 独立跟踪。"
run_gh "Close #80"  issue close 80  --repo "$REPO" --reason "not planned" --comment "执行者：${EXECUTOR} — 伞状长单退役，分别归口至 #322、#111、#108、#109（详见 docs/ISSUES_MASTER_LEDGER.md）。"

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

echo "Completed! (APPLY=$APPLY)"
