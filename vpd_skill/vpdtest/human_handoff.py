"""Local handoff records for explicit human intervention. No transport or credentials."""
from __future__ import annotations

import re
from pathlib import Path

from .util import now_iso, read_json, sha256_obj, write_json

_EVENT_ID_RE = re.compile(r"^[0-9a-f]{64}$")
VALID_RESOLUTIONS = ("resumed", "aborted", "manual_fixed", "ignored")
MAX_RESOLVED_BY_LEN = 64
MAX_NOTE_LEN = 200


def _source(result):
    # A formal run has the same identity in run, suite and experience validate.
    nested = result.get("handoff")
    record = result.get("run_id") or result.get("run")
    if not record and isinstance(nested, dict):
        record = nested.get("run_id")
    if isinstance(record, str) and record:
        return {"record": record}
    if isinstance(result.get("session"), str) and result["session"]:
        return {"record": result["session"],
                **{k: result[k] for k in ("seq", "status") if result.get(k) is not None}}
    return None


def _link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _directory(runs_dir):
    directory = Path(runs_dir) / ".human-handoffs"
    if _link(directory) or directory.resolve() != Path(runs_dir).resolve() / directory.name:
        raise ValueError("人工交接目录须位于本工作区的 runs 下")
    return directory


def register_handoffs(runs_dir, command, result, rows):
    """Idempotently record the local source. Never persist the action text or raw evidence."""
    required = [row for row in rows if row.get("action_required")]
    # suite repeats the stopping child's instruction at the top level.
    if command == "suite" and result.get("action_required") and any(
            row["action_required"] == result["action_required"] for row in required if row is not result):
        required = [row for row in required if row is not result]
    notices = []
    for row in required:
        source = _source(row)
        if source is None and command == "suite" and row is result:
            trigger_run_id = (result.get("suite_action_required") or {}).get("trigger_run_id")
            if isinstance(trigger_run_id, str) and trigger_run_id:
                source = {"record": trigger_run_id}
        if source is None:
            notices.append({"registration": "unbound", "reason": "缺少源记录，请按原 action_required 人工处理"})
            continue
        event_id = sha256_obj(["human-handoff-v1", source, row["action_required"]])
        record = {"event_id": event_id, "source": source}
        if record in notices:
            continue
        try:
            path = _directory(runs_dir) / (event_id + ".json")
            if _link(path):
                raise ValueError("人工交接记录不能是符号链接")
            if path.exists():
                if read_json(path) != record:
                    raise ValueError("交接记录与原事件不符")
            else:
                # Atomic replacement; concurrent producers of this key write identical bytes.
                write_json(path, record)
        except (OSError, ValueError, RuntimeError):
            notices.append({**record, "registration": "unavailable"})
        else:
            notices.append(record)
    return notices


def _load_handoff_record(runs_dir, event_id: str) -> tuple[Path, dict]:
    if not isinstance(event_id, str) or not _EVENT_ID_RE.fullmatch(event_id):
        raise ValueError("需要已登记的完整 event_id")
    directory = _directory(runs_dir)
    path = directory / (event_id + ".json")
    if _link(path):
        raise ValueError("人工交接记录不能是符号链接")
    record = read_json(path)
    if (not isinstance(record, dict) or record.get("event_id") != event_id
            or not isinstance(record.get("source"), dict)
            or not isinstance(record["source"].get("record"), str)
            or not record["source"]["record"]):
        raise ValueError("人工交接记录无效")
    return directory, record


def inspect_handoff(runs_dir, event_id: str) -> dict:
    """Read a registered handoff event and its claim state without mutating disk."""
    directory, record = _load_handoff_record(runs_dir, event_id)
    marker = directory / (event_id + ".claimed")
    if _link(marker) or (marker.exists() and not marker.is_dir()):
        raise ValueError("人工交接领取记录无效")
    claim = "claimed" if marker.is_dir() else "unclaimed"
    return {"event_id": event_id, "source": record["source"], "claim": claim}


def claim_handoff(runs_dir, event_id: str) -> dict:
    """Atomically claim a registered handoff event once without mutating <event_id>.json."""
    directory, record = _load_handoff_record(runs_dir, event_id)
    marker = directory / (event_id + ".claimed")
    try:
        marker.mkdir()
    except FileExistsError:
        if _link(marker) or not marker.is_dir():
            raise ValueError("人工交接领取记录无效")
        claim = "already_claimed"
    else:
        claim = "acquired"
    return {"event_id": event_id, "source": record["source"], "claim": claim}


def resolve_handoff(runs_dir, event_id: str, *, resolved_by: str, resolution: str, note: str = "") -> dict:
    """Record resolution metadata in a separate <event_id>.resolved.json sidecar."""
    directory, record = _load_handoff_record(runs_dir, event_id)
    if not isinstance(resolution, str) or resolution not in VALID_RESOLUTIONS:
        raise ValueError(f"resolution 必须为 {', '.join(VALID_RESOLUTIONS)} 之一")
    if not isinstance(resolved_by, str):
        raise ValueError("resolved_by 必须为非空字符串")
    if any(ord(c) < 32 or ord(c) == 127 for c in resolved_by):
        raise ValueError("resolved_by 不能包含控制字符")
    clean_by = resolved_by.strip()
    if not clean_by or len(clean_by) > MAX_RESOLVED_BY_LEN:
        raise ValueError(f"resolved_by 长度须在 1–{MAX_RESOLVED_BY_LEN} 字符之间")
    if note is None:
        clean_note = ""
    elif isinstance(note, str):
        if any(ord(c) < 32 or ord(c) == 127 for c in note):
            raise ValueError("note 不能包含控制字符")
        clean_note = note.strip()
    else:
        raise ValueError("note 必须为字符串")
    if len(clean_note) > MAX_NOTE_LEN:
        raise ValueError(f"note 长度不能超过 {MAX_NOTE_LEN} 字符")
    res_path = directory / (event_id + ".resolved.json")
    if _link(res_path) or (res_path.exists() and not res_path.is_file()):
        raise ValueError("人工交接处理记录无效")
    payload = {
        "event_id": event_id,
        "resolved_by": clean_by,
        "resolution": resolution,
        "note": clean_note,
        "ts": now_iso(),
    }
    write_json(res_path, payload)
    return {"event_id": event_id, "source": record["source"], "resolved": payload}


def cmd_handoff(ws, args):
    """Inspect a local event, or claim it once for this workspace's host."""
    if args.claim:
        return claim_handoff(ws.runs_dir, args.event_id)
    return inspect_handoff(ws.runs_dir, args.event_id)
