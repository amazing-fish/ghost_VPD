"""命令行入口：python -m vpdtest <command> ...  输出一律为 JSON（stdout）。

退出码：0 命令完成（无论用例结论）；1 使用了 --fail-on 且结论命中；2 需要现场人工接管（action_required）；
3 工具/参数错误（含命令行用法错误 UsageError）。
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback

from . import commands as c
from .human_handoff import cmd_handoff, register_handoffs
from .util import dumps
from .workspace import Workspace


class _Parser(argparse.ArgumentParser):
    """用法错误也输出 JSON 并退出 3：退出码 2 只留给"需要人工接管"，拼错参数不能被当成接管请求。"""

    def error(self, message):
        print(json.dumps({"error": "UsageError", "message": message, "usage": self.format_usage().strip()},
                         ensure_ascii=False))
        sys.exit(3)


def _kv(s: str) -> str:
    if not s.partition("=")[0].strip() or "=" not in s:
        raise argparse.ArgumentTypeError(f"需要 key=value，收到 {s!r}")
    return s


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(prog="vpdtest", description="VPD 手机 APP 智能测试执行器（Skill v0.4）")
    p.add_argument("--workspace", help="数据目录（默认 vpd_skill/data，或环境变量 VPD_WORKSPACE）")
    sub = p.add_subparsers(dest="cmd", required=True)

    h = sub.add_parser("handoff", help="查询或一次领取本工作区的人工交接事件")
    h.add_argument("event_id")
    h.add_argument("--claim", action="store_true", help="原子领取，供宿主去重，不发送通知")

    d = sub.add_parser("doctor", help="检查依赖与设备前置条件")
    d.add_argument("--device")
    d.add_argument("--app")

    u = sub.add_parser("unlock", help="按设备状态唤醒并解锁（PIN 按本地设备映射读取；--lock-secret 可显式选键名，只输一次）")
    u.add_argument("--device")
    u.add_argument("--lock-secret",
                   help="用哪个 secrets 键的 PIN（只传键名，如 LOCK_PIN_TEST；不接受 PIN 本身）")
    u.add_argument("--status", action="store_true",
                   help="只读查看该设备的 unlock-guard 状态，不连接或操作设备")
    u.add_argument("--clear-guard", action="store_true",
                   help="人工核对后显式清除该设备卡住的 unlock-guard 文件，不连接或操作设备")

    lg = sub.add_parser("login", help="单命令原子账号密码登录（仅接受 secrets 键名，不接受明文；遇短信/安全码原地停下交接）")
    lg.add_argument("--app", default="qiankun_hm")
    lg.add_argument("--device")
    lg.add_argument("--authorize", nargs="*", default=[], help="可选副作用授权（account_state 登录/退出/切号已为基础能力，无需显式传入）")
    lg.add_argument("--account-secret", default=None,
                    help="账号对应的 secrets 键名（默认按应用取 QIANKUN_PHONE / MOTOR_PHONE；不接受明文）")
    lg.add_argument("--password-secret", default=None,
                    help="密码对应的 secrets 键名（默认按应用取 QIANKUN_PASSWORD / MOTOR_PASSWORD；不接受明文）")
    lg.add_argument("--timeout", type=float, default=15.0, help="提交登录后的轮询上限秒数（默认 15s）")

    sv = sub.add_parser("switch-vehicle", help="单命令原子按 VIN 尾号切车（需 --authorize vehicle_selection）")
    sv.add_argument("--app", default="qiankun_hm")
    sv.add_argument("--device")
    sv.add_argument("--vin-tail", required=True, help="车架号尾号（1-6 位字母数字，如 000228）")
    sv.add_argument("--authorize", nargs="*", default=[], help="须包含 vehicle_selection 才会下发切车动作")
    sv.add_argument("--timeout", type=float, default=15.0, help="切车轮询上限秒数（默认 15s）")

    ev = sub.add_parser("enter-vpd", help="单命令原子进入 VPD 首页（可选 --vin-tail 顺带切车；未登录时默认自动登录）")
    ev.add_argument("--app", default="qiankun_hm")
    ev.add_argument("--device")
    ev.add_argument("--vin-tail", help="可选：先切换至该车架号尾号车辆（需同时 --authorize vehicle_selection）")
    ev.add_argument("--authorize", nargs="*", default=[], help="可选副作用授权（传 --vin-tail 时须包含 vehicle_selection；登录已为基础能力无需传入）")
    ev.add_argument("--account-secret", default="QIANKUN_PHONE",
                    help="自动登录时使用的账号 secrets 键名（默认 QIANKUN_PHONE）")
    ev.add_argument("--password-secret", default="QIANKUN_PASSWORD",
                    help="自动登录时使用的密码 secrets 键名（默认 QIANKUN_PASSWORD）")
    ev.add_argument("--ensure-home", action="store_true",
                    help="若停留在搜索页或子页时自动退出回到 VPD 首页（默认保留 already_subpage 快速返回）")
    ev.add_argument("--cold-start", action="store_true",
                    help="进入前先强停再冷启动被测 APP")
    ev.add_argument("--timeout", type=float, default=25.0, help="进 VPD 等待上限秒数（默认 25s）")

    ss = sub.add_parser("search-spot", help="P1 原子搜索车位/路点能力（自动进 VPD、清空输入、ENTER 提交并稳态判空）")
    ss.add_argument("--app", default="qiankun_hm")
    ss.add_argument("--device")
    ss.add_argument("--query", required=True, help="非空无空白搜索关键词（车位名称或编号）")
    ss.add_argument("--mode", choices=["name", "code"], default="name")
    ss.add_argument("--expect-park", default=None)
    ss.add_argument("--vin-tail", default=None)
    ss.add_argument("--authorize", nargs="*", default=[])
    ss.add_argument("--timeout", type=float, default=15.0)

    sp = sub.add_parser("start-plan", help="P1 原子发起算路能力（默认车位或搜索结果算路，绝不点开始控车）")
    sp.add_argument("--app", default="qiankun_hm")
    sp.add_argument("--device")
    sp.add_argument("--mode", choices=["default_spot", "search"], default="default_spot")
    sp.add_argument("--query", default=None)
    sp.add_argument("--vin-tail", default=None)
    sp.add_argument("--authorize", nargs="*", default=[])
    sp.add_argument("--timeout", type=float, default=25.0)

    g = sub.add_parser("sysdiag", help="只读整屏诊断：窗口表 + 整屏树 + APP 白名单截图 + 系统弹窗登记比对")
    g.add_argument("--app", default="motor_hm")
    g.add_argument("--device")
    g.add_argument("--dismiss", action="store_true",
                   help="命中已登记且已评审的良性系统弹窗时，用原子能力关闭（默认只诊断不动作）")

    o = sub.add_parser("observe", help="采集一次观测（Agent 单步探索用）")
    o.add_argument("--app", help="省略时沿用会话 APP；新会话默认 motor_hm")
    o.add_argument("--device")
    o.add_argument("--session", default="default")
    o.add_argument("--label")
    o.add_argument("--keep-awake", type=float, default=15.0, metavar="MIN",
                   help="设备亮屏解锁时把熄屏时间覆盖为 MIN 分钟（默认 15 分钟 > 10min；传 0 关闭）")

    a = sub.add_parser("act", help="执行一个受约束的动作并观测结果（按 --session 累计会话动作预算）")
    a.add_argument("action", choices=["tap", "back", "home", "swipe", "launch", "resume", "stop_app", "input", "wait",
                                      "monitor"])
    a.add_argument("--app", help="省略时沿用会话 APP；新会话默认 motor_hm")
    a.add_argument("--device")
    a.add_argument("--session", default="default")
    a.add_argument("--target", help="targets.json 中的目标 ID")
    a.add_argument("--select", help="现场选择器（仅限有 UI 树的页面）：text=<文字> / text~=<包含> / id=<id> / xpath=<表达式>；"
                                    "多匹配/不可见/部分可见/执行前失效都不下发并返回诊断")
    a.add_argument("--within", help="--select 的查找范围：type=<控件类型> / id=<容器 id> / pane=first|last；相对 swipe 另支持 target=<已登记容器目标>")
    a.add_argument("--point", help="仅 tap/input：窗口内整数像素 x,y（px，不是0..1比例/vp）；须同会话先 observe 并给 --basis。"
                                     "受接收者与 policy 校验；匿名 Checkbox 请用已登记目标，不是裸坐标绕过；swipe 不支持")
    a.add_argument("--basis", help="坐标依据说明")
    a.add_argument("--side-effect", default="navigation",
                   help="--select/--point 目标的副作用声明（例如 user_data），须与 --authorize 一致才会放行")
    a.add_argument("--allow-input", action="store_true",
                   help="允许向 --select/--point 定位的输入框输入（非敏感测试数据；值会记入会话，密钥不能这样输入）")
    a.add_argument("--text")
    a.add_argument("--clear", action="store_true", help="input 前先清空输入框（真机 inputText 是追加）")
    a.add_argument("--direction", choices=["up", "down"], help="swipe 方向（默认 up）")
    a.add_argument("--start", help="swipe 起点相对比例 fx,fy（0..1）；须同时给 --end 和唯一已知滚动 --within，可用 target=<已登记容器目标>")
    a.add_argument("--end", help="swipe 终点相对比例 fx,fy（0..1），与 --direction/--point/--duration 互斥")
    a.add_argument("--speed", type=int, help="相对 swipe 速度整数200..40000 px/s（默认2000）；不是时长")
    a.add_argument("--expect", help="期望到达的状态 ID")
    a.add_argument("--expect-text", help="动作后可见文字中应出现的正则（未声明状态的页面用它作后置条件）")
    a.add_argument("--capture-transient", type=float, help="tap前开启短提示帧流，并采集触发后0.05..10秒；未就绪不提交，不自动重试")
    a.add_argument("--capture-ready-timeout", type=float,
                   help="配合--capture-transient：等待首个合格帧0.05..10秒；省略沿用5秒，未就绪仍不下发")
    a.add_argument("--timeout", type=float, default=8)
    a.add_argument("--duration", type=float, help="wait/monitor 的时长（秒）")
    a.add_argument("--interval", type=float, default=2, help="monitor 采样间隔（秒）")
    a.add_argument("--watch", action="append", help="monitor 关注的文字 name=正则，如 tor=接管|请注意")
    a.add_argument("--authorize", nargs="*", default=[], help="本步显式授予的 gated/supervised 副作用；VPD进入/算路随任务许可，无需传入")
    a.add_argument("--supervisor", help="在场监护人：授予 vehicle_motion/vehicle_control 时必填")
    a.add_argument("--step-id")
    a.add_argument("--keep-awake", type=float, default=15.0, metavar="MIN",
                   help="设备亮屏解锁时把熄屏时间覆盖为 MIN 分钟（默认 15 分钟 > 10min；传 0 关闭）")

    r = sub.add_parser("run", help="回归执行一条用例（每次 run 拥有独立动作预算，不计入 act --session）")
    r.add_argument("case")
    r.add_argument("--device")
    r.add_argument("--env", action="append", type=_kv, help="声明环境事实 key=value，如 account_state=logged_out")
    r.add_argument("--data", action="append", type=_kv, help="本轮声明的非敏感测试数据 key=value；仅限用例显式 runtime 字段，不是独立证据")
    r.add_argument("--trial", help="试用一条经验候选（不采纳）")
    r.add_argument("--record-replay", action="store_true", help="把结果记入用例的 replays（晋级依据）")
    r.add_argument("--authorize", nargs="*", default=[],
                   help="本次运行显式授予：gated（vehicle_selection/user_data）"
                        "或 supervised（vehicle_motion/vehicle_control，须同时 --supervisor）；"
                        "登录/退出/切号（account_state）为基础能力、VPD进入/算路随任务许可，均无需显式授予；"
                        "不可逆账号注销/解绑/升级/支付/清数据不可授予")
    r.add_argument("--supervisor", help="在场监护人（姓名或工号）：授予 vehicle_motion/vehicle_control 时必填，记入报告")
    r.add_argument("--keep-awake", type=float, default=15.0, metavar="MIN",
                   help="开始测试后把熄屏时间覆盖为 MIN 分钟（默认 15 分钟 > 10min；传 0 关闭）")
    r.add_argument("--restore-keep-awake", dest="restore_keep_awake", action="store_true", default=True,
                   help="测试结束时自动恢复覆盖前的熄屏时间（默认开启）")
    r.add_argument("--no-restore-keep-awake", dest="restore_keep_awake", action="store_false",
                   help="测试结束时不恢复熄屏时间覆盖（保留至自动超时）")
    r.add_argument("--propose", action="store_true",
                   help="运行完成后将定位/等待经验候选写入 runs/.experience-candidates/（默认关闭，不污染 data/experience/）")
    r.add_argument("--dry-run-before-motion", action="store_true",
                   help="免运动演练：执行完所有非控车前置与算路步骤后，在首个 vehicle_motion 步骤前自动安全止步，不触发控车")
    r.add_argument("--fail-on", nargs="*", default=[], choices=["failed", "error", "blocked", "pending", "not_applicable"])

    s = sub.add_parser("suite", help="执行用例集并产出双态汇总报告（MD+HTML）")
    s.add_argument("suite")
    s.add_argument("--device", action="append")
    s.add_argument("--data", action="append", type=_kv,
                   help="本轮套件声明的非敏感运行参数 key=value；仅转发给显式声明该字段的用例，拒绝拼错/未声明字段")
    s.add_argument("--authorize", nargs="*", default=[],
                   help="同 run：授予的副作用对集合内每条用例生效，但每条用例只拿到自己申请的那部分")
    s.add_argument("--supervisor", help="同 run：授予 vehicle_motion/vehicle_control 时必填")
    s.add_argument("--keep-awake", type=float, default=15.0, metavar="MIN",
                   help="开始套件后把熄屏时间覆盖为 MIN 分钟（默认 15 分钟 > 10min；传 0 关闭）")
    s.add_argument("--restore-keep-awake", dest="restore_keep_awake", action="store_true", default=True,
                   help="套件结束时自动恢复覆盖前的熄屏时间（默认开启）")
    s.add_argument("--no-restore-keep-awake", dest="restore_keep_awake", action="store_false",
                   help="套件结束时不恢复熄屏时间覆盖（保留至自动超时）")
    s.add_argument("--propose", action="store_true",
                   help="套件内每条用例完成后将经验候选写入 runs/.experience-candidates/（默认关闭）")
    s.add_argument("--fail-on", nargs="*", default=[], choices=["failed", "error", "blocked", "pending", "not_applicable"])

    e = sub.add_parser("explore", help="在允许的页面、动作和预算内探索并产出双态报告（MD+HTML）")
    e.add_argument("--app", default="motor_hm")
    e.add_argument("--start", required=True)
    e.add_argument("--device")
    e.add_argument("--budget", type=int, default=30)
    e.add_argument("--goal")
    e.add_argument("--prefer", nargs="*", help="优先尝试包含这些文字的元素（Agent 的路径选择）")
    e.add_argument("--keep-awake", type=float, default=15.0, metavar="MIN",
                   help="开始探索后把熄屏时间覆盖为 MIN 分钟（默认 15 分钟 > 10min；传 0 关闭）")
    e.add_argument("--restore-keep-awake", dest="restore_keep_awake", action="store_true", default=True,
                   help="探索结束时自动恢复覆盖前的熄屏时间（默认开启）")
    e.add_argument("--no-restore-keep-awake", dest="restore_keep_awake", action="store_false",
                   help="探索结束时不恢复熄屏时间覆盖（保留至自动超时）")

    cs = sub.add_parser("case", help="用例 lint / 探索转候选 / 晋级")
    csub = cs.add_subparsers(dest="case_cmd", required=True)
    x = csub.add_parser("inspect-scope", help="只读检查历史证据中的候选范围；不校准、不生成预期或用例")
    x.add_argument("--input", required=True, help="仅包含 template_id 与 candidate_target 的 JSON 文件")
    x.add_argument("--evidence-dir", required=True, help="本机已有的 run/session 证据目录；不连接设备")
    x.add_argument("--obs-id", required=True, help="该目录下的单个观测 ID，例如 obs-0001")
    x = csub.add_parser("instantiate", help="预览参数母版的冻结实例；--write 仅新建 draft，不运行或审批")
    x.add_argument("--input", required=True, help="包含模板、独立期望来源与已登记范围目标的 JSON 文件")
    x.add_argument("--write", action="store_true", help="lint 通过后独占创建新用例；不覆盖、不批准、不晋级")
    x = csub.add_parser("readiness", help="只读区分记录成熟度/重放与当前审核有效性；不证明原件完整或现场可执行",
                        description="记录成熟度与重放摘要不等于当前审核有效性；本命令不提供全部原件完整性证明，也不评估现场执行资格。")
    x.add_argument("cases", nargs="*", help="预期资产ID；不传则仅枚举当前目录，不推断缺源件")
    x.add_argument("--role", help="按资产角色筛选，如 framework_smoke / capability_precondition / business_vpd_core / business_k89_map")
    x.add_argument("--to", choices=["candidate", "replay_verified", "regression"], help="不传则预检现有定义的下一阶段")
    x.add_argument("--reviewer")
    x.add_argument("--allow-offline", action="store_true")
    x.add_argument("--known-issue")
    x = csub.add_parser("lint")
    x.add_argument("case")
    x = csub.add_parser("from-exploration")
    x.add_argument("--run", required=True)
    x.add_argument("--transitions", nargs="+", required=True)
    x.add_argument("--new-id", required=True)
    x = csub.add_parser("from-session", help="把 observe/act 会话提炼为候选用例（保留到原始事件的关联）")
    x.add_argument("--session", required=True)
    x.add_argument("--new-id", required=True)
    x.add_argument("--app", required=True)
    x.add_argument("--goal", help="原始测试目标（文字）")
    x.add_argument("--title")
    x.add_argument("--drop", action="append", help="排除与目标无关的动作并写明理由：A4=理由 或 A4-A7=理由")
    x = csub.add_parser("review", help="只读查看资产来源、审核状态与当前绑定版本")
    x.add_argument("case")
    x = csub.add_parser("review-route", help="按判据、动作和原件分流复核；只读，不批准")
    x.add_argument("case")
    x.add_argument("--evidence-run")
    x = csub.add_parser("approve", help="记录人或独立 Agent 的审核；不晋级、不确认 Oracle、不授动作权限")
    x.add_argument("case")
    x.add_argument("--reviewer", required=True)
    x.add_argument("--basis", required=True)
    x.add_argument("--review-kind", choices=["human", "agent"], default="human")
    x.add_argument("--evidence-run")
    x.add_argument("--independent-ref")
    x = csub.add_parser("revoke-review", help="撤销已有资产审核，保留历史；不改成熟度或产品结论")
    x.add_argument("case")
    x.add_argument("--reviewer", required=True)
    x.add_argument("--basis", required=True)
    x = csub.add_parser("promote")
    x.add_argument("case")
    x.add_argument("--to", required=True, choices=["candidate", "replay_verified", "regression"])
    x.add_argument("--reviewer")
    x.add_argument("--allow-offline", action="store_true")
    x.add_argument("--known-issue", help="重放稳定复现产品失败时登记的缺陷单/Issue（用例照常判失败，不改预期）")
    x.add_argument("--human-verified", action="store_true", help="人工核对前提/步骤/预期与真机截图后直通晋级 regression（免 2× 重放与 replays 大字段）")
    x.add_argument("--basis", help="人工看图直通晋级的依据（例如 run_id 与核验结论）")
    x = csub.add_parser("recover-known-failure", help="将 regression+known_failure 用例在修复复验后受控恢复为 conforming")
    x.add_argument("case")
    x.add_argument("--reviewer", required=True)
    x.add_argument("--basis", required=True)
    x.add_argument("--allow-offline", action="store_true")

    ss = sub.add_parser("session", help="查看 observe/act 探索会话轨迹并产出双态报告（MD+HTML）")
    ss.add_argument("session")
    ss.add_argument("--goal", help="可选：写入会话探索报告的目标说明")
    ss.add_argument("--no-report", action="store_true", help="仅输出 JSON 摘要，不落盘 report.md / report.html")

    k = sub.add_parser("knowledge", help="知识条目管理")
    ksub = k.add_subparsers(dest="k_cmd", required=True)
    x = ksub.add_parser("search", help="检索产品要求 / 操作经验 / 现场观察，附来源、适用范围、验证状态、可调用命令")
    x.add_argument("query", nargs="+", help="检索词，空格分隔")
    x.add_argument("--app")
    x.add_argument("--role", nargs="*", choices=["requirement", "operation", "observation", "background"])
    x.add_argument("--app-version")
    x.add_argument("--device-form", choices=["bar", "foldable"])
    x.add_argument("--device", help="从设备只读取得 APP 版本与屏幕形态（需同时给 --app）")
    x.add_argument("--env", action="append", type=_kv, help="其他事实 key=value，如 account_state=logged_in")
    x.add_argument("--limit", type=int, default=8, help="每类最多返回条数")
    ksub.add_parser("list")
    x = ksub.add_parser("show")
    x.add_argument("id")
    x = ksub.add_parser("add")
    x.add_argument("file")
    x = ksub.add_parser("confirm")
    x.add_argument("id")
    x.add_argument("--reviewer", required=True)
    x.add_argument("--basis")
    x = ksub.add_parser("resolve")
    x.add_argument("--subject", required=True)
    x.add_argument("--keep", required=True)
    x.add_argument("--reviewer", required=True)
    x.add_argument("--reason", required=True)
    x = ksub.add_parser("import-repo")
    x.add_argument("--repo", required=True)
    x.add_argument("--file", required=True)
    x.add_argument("--var", required=True)

    xp = sub.add_parser("experience", help="经验候选：验证 / 采纳 / 回滚")
    xp.add_argument("--app", default="motor_hm")
    xsub = xp.add_subparsers(dest="x_cmd", required=True)
    xs = [xsub.add_parser("list"), xsub.add_parser("ledger")]
    x = xsub.add_parser("validate")
    x.add_argument("id")
    x.add_argument("--suite")
    x.add_argument("--cases", nargs="*")
    x.add_argument("--device", action="append", required=True)
    xs.append(x)
    x = xsub.add_parser("adopt")
    x.add_argument("id")
    x.add_argument("--reviewer")
    xs.append(x)
    x = xsub.add_parser("rollback")
    x.add_argument("--to-version", type=int, required=True)
    x.add_argument("--reason", required=True)
    xs.append(x)
    for x in xs:  # 写在子命令之后也生效；SUPPRESS 保证不写时不覆盖父命令上的 --app
        x.add_argument("--app", default=argparse.SUPPRESS, help="同 experience --app")

    cn = sub.add_parser("console", help="本机控制台：NEXT 投屏、手动操作与运行进度（只监听 127.0.0.1）")
    cn.add_argument("--device", help="设备标识（如 <backend>:<serial>）；省略且未配置设备时只显示运行进度")
    cn.add_argument("--no-device", action="store_true", help="不连接设备，只显示运行进度")
    cn.add_argument("--host", default="127.0.0.1", help="只允许 127.0.0.1 / localhost")
    cn.add_argument("--port", type=int, default=8765, help="0 表示随机端口")
    cn.add_argument("--source", choices=["auto", "stream", "snapshot"], default="auto",
                    help="auto：uitest 帧流（需 hmdriver2），失败回退 snapshot_display 轮询")
    cn.add_argument("--view-only", action="store_true", help="只看不操作")
    cn.add_argument("--max-fps", type=float, default=12.0)
    cn.add_argument("--keep-awake", type=float, metavar="MIN",
                    help="控制台运行期间把熄屏时间覆盖为 MIN 分钟，退出时恢复原值（不解锁）")
    cn.add_argument("--duration", type=float, help="运行 N 秒后自动退出（默认一直运行到 Ctrl+C）")

    t = sub.add_parser("template-crop", help="从观测截图裁剪模板")
    t.add_argument("--app", default="motor_hm")
    t.add_argument("--obs-dir", required=True)
    t.add_argument("--bounds", required=True, help="x1,y1,x2,y2")
    t.add_argument("--name", required=True)
    return p


HANDLERS = {"handoff": cmd_handoff, "doctor": c.cmd_doctor, "observe": c.cmd_observe, "act": c.cmd_act, "run": c.cmd_run,
            "suite": c.cmd_suite, "explore": c.cmd_explore, "case": c.cmd_case, "knowledge": c.cmd_knowledge,
            "experience": c.cmd_experience, "template-crop": c.cmd_template_crop, "session": c.cmd_session,
            "unlock": c.cmd_unlock, "login": c.cmd_login, "switch-vehicle": c.cmd_switch_vehicle,
            "enter-vpd": c.cmd_enter_vpd, "search-spot": c.cmd_search_spot, "start-plan": c.cmd_start_plan, "sysdiag": c.cmd_sysdiag, "console": c.cmd_console}


def main(argv=None) -> int:
    from .run_diagnostic import exception_diagnostic
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        offline_scope = args.cmd == "handoff" or (args.cmd == "case" and args.case_cmd == "inspect-scope")
        ws = (Workspace(args.workspace, load_local_config=False) if offline_scope
              else Workspace(args.workspace))
        if getattr(args, "authorize", None):
            ws.policy().check_grants(args.authorize)
        out = HANDLERS[args.cmd](ws, args)
    except (ValueError, PermissionError, FileNotFoundError, FileExistsError) as e:
        print(json.dumps({"error": type(e).__name__, "message": str(e), **exception_diagnostic(e)}, ensure_ascii=False))
        return 3
    except KeyboardInterrupt as e:
        print(json.dumps({"error": type(e).__name__, "message": str(e), **exception_diagnostic(e)},
                         ensure_ascii=False))
        return 130
    except Exception as e:  # 工具缺陷：保留堆栈，不伪装成用例结论
        print(json.dumps({"error": type(e).__name__, "message": str(e), "trace": traceback.format_exc()[-2000:], **exception_diagnostic(e)},
                         ensure_ascii=False))
        return 3
    res = out.get("results")
    rows = [out] + ([r for r in res if isinstance(r, dict)] if isinstance(res, list) else [])
    # Other commands can echo arbitrary user-authored data (e.g. knowledge show).
    if args.cmd in ("run", "suite", "explore", "act", "observe", "unlock", "login",
                    "switch-vehicle", "enter-vpd", "search-spot", "start-plan", "sysdiag") or (
            args.cmd == "experience" and args.x_cmd == "validate"):
        if not (args.cmd == "suite" and isinstance(out.get("human_handoffs"), list) and out["human_handoffs"]):
            handoffs = register_handoffs(ws.runs_dir, args.cmd, out, rows)
            if handoffs:
                out["human_handoffs"] = handoffs
    print(dumps(out))
    if (args.cmd == "case" and args.case_cmd == "inspect-scope"
            and out.get("inspection_errors")):
        return 3  # Invalid evidence is a tool error, not a product pass/fail.
    if (args.cmd == "case" and args.case_cmd == "readiness"
            and out.get("summary", {}).get("inspection_errors")):
        return 3  # Report all rows, but never hide an unexpected inspection fault behind exit 0.
    if any(r.get("action_required") for r in rows):
        return 2  # 需要现场人工接管：任何调用方都不能把它当成普通结论
    verdicts = [r.get("verdict") for r in rows]
    return 1 if set(getattr(args, "fail_on", []) or []) & set(verdicts) else 0


if __name__ == "__main__":
    sys.exit(main())
