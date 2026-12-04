# 厂商框架伴生接入治理：Hypium 红线与契约（#359）

> 实测锚点：2026-12-04，华为工作机 `Python 3.11.9 x64`、`hypium / xdevice / xdevice-ohos / xdevice-devicetest == 26.0.0.300`、真机 `GRL-AL10`（`OpenHarmony-7.0.0.111` · `uitest 7.0.0.1` · `hdc 3.1.0e`）。  
> 适用边界：本文只约定未来将 Hypium 或同类厂商测试框架作为**可选伴生适配层**接入 `vpdtest` 时必须满足的治理红线与坑位，**不**将 `hypium` 引入 `vpd_skill/requirements.txt` 必选依赖，也**不**替代 `vpdtest` 上层的 `Policy` / `UiTree` / `Dispatcher` / `ReplayDevice` 治理链。

---

## 1. 两条不可协商的接入红线

| 红线 | 一手实测事实（`hypium 26.0.0.300`） | 强制处置 |
| --- | --- | --- |
| **① 不许向厂商上报（遥测关闭）** | 默认配置缺失时 `telemetry status` 为 `True`；当前版本虽因两道运行时闸门实测 `0` 次出网，但依赖时间戳门控而非设计保证 | 接入前**幂等且 fail-closed** 执行 `python -m hypium telemetry disable`（非零退出须中止接入） |
| **② 不许污染进程 `stdout`** | Hypium 将 `StreamHandler(sys.stdout)` 挂在未注册于 `loggerDict` 的 `logging.Logger("HypiumEventManager")` 上，每次 `connect()` 向 `stdout` 泄漏约 **1.7 KB**（实测 1,842 B），直接击穿 `json.loads(stdout)` | **必须在 `import hypium` 之前** 设置 `sys.log_mode = "no_console"` |

---

## 2. 红线 ① 实测证据：遥测机制与幂等关闭

### 2.1 `close()` 内的上报链路与两道运行闸门

`hypium/action/device/uidriver.py:169` 的 `UiDriver.close()` 会调用 `hypium.dfx.tracker.Tracker.upload()`（`staticmethod`，0 个位置参数；与 `sys.modules` 中无 `xdevice.` 前缀的 `_core.analysis.tracker.Tracker` 不是同一对象，监控后者会产生 `upload_invocations=0` 假阴性）：

```python
def upload():
    try:
        if not Tracker.is_sdk_mode():
            return                                    # 闸 1：非 SDK 模式直接放弃
        need = Tracker.upload_manager.need_upload()   # 闸 2：时间戳门控（upload_interval=3600s）
    except Exception:
        ...
    if not need:
        return
    ...
```

### 2.2 三场景 HTTP 拦截计数实测

对 `requests.post/get` 全量打桩拦截后执行 `connect + op + close`（全程 `rc=0`）：

| 场景 | `Tracker.upload()` 被调用 | 实际出网尝试 |
| --- | ---: | ---: |
| 遥测 `disabled` | 1 | **0** |
| 遥测 `enabled` | 1 | **0** |
| 全新机器（无 `~/.hypium/hypium_config`） | 1 | **0** |

- 本地 `~/.xdevice/events_<md5>.db` 的 `eventdata` 表始终保留 1 行（`907001003 TestTaskDebug`, `uploaded=0`），数十次 `connect` 未累积。
- **不能将“实测 0 出网”当作安全保证**：`need_upload()` 受时间间隔与 `uploaded=0` 存量门控，条件变化即可触发外发。

### 2.3 显式关闭的幂等性与配置格式

```bash
python -m hypium telemetry disable   # 生成 ~/.hypium/hypium_config（160 B, base64(JSON)）
python -m hypium telemetry status    # 输出 Telemetry enable status: False
```

- 解码内容：`{"model_init": "", "privacy_confirmed": "telemetry_disable", "version": "", "timestamp": "..."}`。
- 当 `~/.hypium/hypium_config` 不存在时，`privacy_confirmed == "" != "telemetry_disable"` 会使 `status` 报 `True`（默认开启的根因）；移除文件回退 `True`、恢复后回到 `False`，命令完全幂等。

---

## 3. 红线 ② 实测证据：`stdout` 洁净与磁盘日志清理

常规日志屏蔽手段在 Hypium 上几乎全部失效，原因在于其真实 `StreamHandler(sys.stdout)` 挂载于 `logging.Logger("HypiumEventManager")` 且不进入 `logging.Logger.manager.loggerDict`。

### 3.1 七种方案单进程对照实测

| 方案 | `stdout` 残留 | `stderr` | 日志可观察 | 结论 |
| --- | --- | --- | --- | --- |
| **`sys.log_mode = "no_console"`（`import hypium` 前）** | **19 B（纯 JSON）** | 0 B | 无 | **默认必选方案** |
| 给真实 `StreamHandler` 挂 `Filter(lambda _: False)`（import 后与 connect 后各挂一次） | 66 B（纯 JSON） | 0 B | 无 | 备选方案 |
| `gc` 扫描替换 handler stream 至 `stderr` | 141 B | 1,743 B | 有 | 仅限本地排障 |
| `contextlib.redirect_stdout` | 仍泄漏 | — | — | 无效（handler 已绑定旧 stream 对象） |
| `import hypium` 之后设置 `sys.log_mode` | 仍泄漏 | — | — | 无效（`_init_global_logger()` 仅首次导入读取） |
| 单次 `removeHandler + NullHandler` | 漏 335 B | — | — | 无效（`connect()` 期间会重建 logger） |
| `log_level="ERROR"` | 不支持 | — | — | 无效（仅接受 `debug`/`info`，框架输出告警） |

### 3.2 伴生接入强制预处理参考片段

未来任何可选 Hypium 适配层在导入 `hypium` 前必须执行等效预处理（严禁顶层静态 `import hypium`）：

```python
def prepare_hypium():
    """Hypium 接入前的强制预处理。幂等，失败时 fail-closed 中止接入。"""
    import subprocess
    import sys

    # ① 遥测显式关闭（幂等；不假设默认关闭，失败必须中止）
    proc = subprocess.run(
        [sys.executable, "-m", "hypium", "telemetry", "disable"],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"hypium telemetry disable failed (rc={proc.returncode})")

    # ② 禁止日志写入 stdout —— 必须在首次 import hypium 之前设置
    sys.log_mode = "no_console"

    # ③ 仅在预处理全部通过后按需延迟导入
    import hypium  # noqa: PLC0415

    return hypium
```

### 3.3 仍未覆盖的磁盘日志：`reports/<ts>/task_log.log`

- `sys.log_mode = "no_console"` **无法屏蔽 `FileHandler`**：`xdevice/_core/context/env_pool.py:72`（`_start_task_log()` → `RuntimeLogs.start_task_log()`）每次 `connect()` 都会新建 `reports/<timestamp>/task_log.log`（实测 1,196 B / 17 行；38 次 connect 产生 38 个目录）。
- 38 个实测文件中设备 SN 均已由框架脱敏（`2SR0xxxxxxxx02019`，完整 SN 命中 `0`），但长期运行会持续堆积目录。
- **适配层清理约定**：仅允许清理**归属当前会话**的 `reports/<ts>/` 目录——优先为每次会话配置隔离的工作/报告根目录，或读取框架暴露的本次会话日志路径（或在 `connect()` 窗口与清理阶段加进程间互斥锁串行化）；在并发任务共享同一 `reports/` 目录且未建立上述归属/串行保证前，**禁止**仅凭前后目录列表差集执行删除（避免误删并发任务的活跃日志）。

---

## 4. 伴生接入踩坑清单（8 条，已逐项实测验证）

1. **`no_console` 时序硬约束**：必须在首次 `import hypium` 之前设置 `sys.log_mode = "no_console"`；晚设完全无效。
2. **`UiDriver.close()` 含遥测钩子**：`hypium/action/device/uidriver.py:169` 的 `close()` 会触发 `Tracker.upload()`，不可误以为仅释放连接。
3. **`HdcDevice` 接口与签名**：`vpdtest/devices/harmony_hdc.py:315`（`class HdcDevice`）与 `:318`（`__init__(self, serial=None, hdc="hdc", timeout_s=20.0, pin_pad_layout=None)`）无 `close()` 方法，且参数名是 `serial=` 而非 `sn=`（传 `sn=` 会 `TypeError`）。
4. **锁屏态 `hdc` 动作“假成功”**：`hdc` 进程退出码在锁屏 `tap`/`inputText` 时恒为 `0` 而界面无变化，必须依赖 `classify_output()`（`vpdtest/devices/harmony_hdc.py:73`）与 `execute.py` 的动作后观测复核。
5. **系统熄屏覆盖会被重置为 10 s**：解锁前执行 `power-shell timeout -o 600000` 会被系统覆写（`hidumper -s 3301` 实测 `OverrideTimeout=10000ms`）；必须在**解锁之后**设置，且与使用动作放在同一进程紧邻执行。
6. **禁止导入 `xdevice._core.analysis.db`**：导入即抛 `InvalidRequestError: Table 'eventdata' is already defined for this MetaData instance`；读取遥测库必须走只读 URI `sqlite3.connect(f"file:{path}?mode=ro", uri=True)`。
7. **Tracker 真实模块名**：`sys.modules` 中为 `_core.analysis.tracker`（无 `xdevice.` 前缀），而 `close()` 实际调用的是门面类 `hypium.dfx.tracker.Tracker`。
8. **PowerShell `||` 陷阱**：Windows PowerShell 5.1 中 `cmd || true` 非 bash 语义，会报 `ParserError` 并吞掉 `$LASTEXITCODE`；探针或脚本在 PowerShell 下必须显式检查 `$LASTEXITCODE`。

---

## 5. 能力边界、已验证证据与上线前剩余门禁

### 5.1 工作机已核实事实（2026-12-04）

- **能力边界**：`hypium 26.0.0.300` 无内置 `ocr` 方法（画面层 OCR 如 `#346/#347/#142` 应通过离线 OCR 引擎正交作用于 `screen.png`）；`capture_screen()` 仅支持 JPEG（传 `.png` 抛 `HypiumParamError`）；`connect()` 冷启动耗时 **9.1–10.9 s**，单用例短进程模式不划算，仅适合长进程 Suite 复用或按需多指手势伴生。
- **共存性**：在 `GRL-AL10 / OH-7.0.0.111` 上，`connect()` 存活期间并发执行 `snapshot_display`、`uitest screenCap`、`uitest dumpLayout` 全部 `rc=0`；与 `hmdriver2 1.4.3` **交替使用**未出现 `/data/local/tmp/agent.so` 或 `uitest` daemon 冲突。
- **已验证的 `hdc` 路径安全基线**：经单次人工授权在测试机空白搜索框输入无害哨兵串 `Zq7SentinelX9981`，全量扫描宿主 27,546 个文件，确认 `~/.xdevice`、`~/.hypium`、`vpd_skill/runs` 零明文命中（`hdc` 调用路径不回显输入文本），且 `hdc` 写调用断连无隐式重发；测试后已清理全部探针文件并还原熄屏覆盖。

### 5.2 未来若正式实现 `HypiumDevice` 写操作适配器前须补齐的 2 项门禁

1. **Hypium RPC 明文日志门禁**：上述哨兵串核验覆盖的是 `hdc` 路径；在允许 `UiDriver.input_text(...)` 处理任何用户输入前，须实测验证 `reports/<ts>/task_log.log` 不记录 `input_text` 明文（或者硬性规定 `secret=True` 的敏感输入一律只走 `HdcDevice`，永不经由 Hypium `input_text`）。
2. **Hypium RPC 断连回执门禁**：须对 `UiDriver` 写调用注入断连故障，确认适配层 100% 映射为 `DeviceResult(sent=None)` 触发 `dispatch_effect_unknown` 阻断重入，且 Hypium SDK 内部无隐式重发；同时核验与 `console/frames.py`（8012 帧流）**同时并发**而非仅交替运行时的互斥边界。
