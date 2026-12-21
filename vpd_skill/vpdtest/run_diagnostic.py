"""Best-effort run failure location, independent of the evidence journal.

This is not a verdict or a device-stop receipt. Never call device/safety methods.
"""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

_OBS_RE = re.compile(r"^obs-([0-9]{4,})$")


def _is_reparse_point(path: Path) -> bool:
    try:
        return bool(
            getattr(path.lstat(), "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        )
    except OSError:
        return False


def _latest_obs_evidence(run_dir: Path):
    """Pure filesystem scan for the newest observation screenshot (never touches device/safety)."""
    try:
        obs_root = run_dir / "obs"
        if not obs_root.is_dir() or obs_root.is_symlink() or _is_reparse_point(obs_root):
            return None
        candidates = []
        for entry in obs_root.iterdir():
            m = _OBS_RE.match(entry.name)
            if m and entry.is_dir() and not entry.is_symlink() and not _is_reparse_point(entry):
                candidates.append((int(m.group(1)), entry.name, entry))
        corrupt_skipped = []
        for _, oid, folder in sorted(candidates, reverse=True):
            obs_file = folder / "observation.json"
            if obs_file.is_symlink() or _is_reparse_point(obs_file):
                corrupt_skipped.append(oid)
                continue
            if not obs_file.is_file():
                if obs_file.exists():
                    corrupt_skipped.append(oid)
                continue
            try:
                obs = json.loads(obs_file.read_text(encoding="utf-8"))
            except (OSError, ValueError, RecursionError):
                corrupt_skipped.append(oid)
                continue
            if not isinstance(obs, dict) or not obs:
                corrupt_skipped.append(oid)
                continue
            shot = obs.get("screenshot") if isinstance(obs.get("screenshot"), dict) else {}
            status = shot.get("status") or ("ok" if shot.get("path") else "missing")
            rel = shot.get("path").replace("\\", "/") if isinstance(shot.get("path"), str) else None
            return {
                "obs_id": oid,
                "ts": obs.get("ts"),
                "state": (obs.get("page") or {}).get("state") if isinstance(obs.get("page"), dict) else None,
                "foreground": obs.get("foreground"),
                "screenshot": rel,
                "screenshot_status": status,
                "sha256": shot.get("sha256"),
                **({"screenshot_reason": shot.get("reason") or shot.get("error")} if status != "ok" else {}),
                **({"fallback_from_corrupt": True, "corrupt_observations_skipped": corrupt_skipped} if corrupt_skipped else {}),
            }
    except (Exception, KeyboardInterrupt):
        return None
    return None


class RunDiagnostic:
    def __init__(self):
        self.store = None
        self.phase = "initialization"
        self.step = None
        self.context = None
        self.record = None

    def allocated(self, store):
        self.store = store

    def capture(self, error):
        if self.store is None or self.record is not None:
            return
        last_ev = _latest_obs_evidence(Path(self.store.dir))
        record = {"schema_version": 1, "run_id": self.store.run_id, "dir": str(self.store.dir),
                  "state": "interrupted" if isinstance(error, KeyboardInterrupt) else "tool_error",
                  "phase": self.phase, "step": self.step, "error_type": type(error).__name__,
                  "persisted": False,
                  "safety": {"motion_armed": None, "motion_timeout": None, "safety_hold": None},
                  **({"last_evidence": last_ev} if last_ev is not None else {})}
        self.record = record
        # Attach first: even serialization or writing failures retain the locator.
        try:
            error.run_diagnostic = record
        except (Exception, KeyboardInterrupt):
            pass  # An exception may reject attributes; the independent file still helps.
        try:
            ctx = self.context
            if ctx is not None:
                motion = ctx.__dict__.get("motion")
                if motion is not None:
                    for field in ("armed", "timeout"):
                        if field in motion.__dict__:
                            record["safety"]["motion_" + field] = motion.__dict__[field] is not None
                if "safety_hold" in ctx.__dict__:
                    record["safety"]["safety_hold"] = ctx.__dict__["safety_hold"] is not None
        except (Exception, KeyboardInterrupt):
            pass  # Optional safety metadata must not prevent recording the known location.
        try:
            target = Path(self.store.dir) / "run_diagnostic.json"
            temporary = target.with_suffix(".json.tmp")
            data = json.dumps({**record, "persisted": True}, ensure_ascii=False, allow_nan=False)
            with temporary.open("x", encoding="utf-8") as stream:
                stream.write(data)
            os.replace(temporary, target)
            record["persisted"] = True
        except (Exception, KeyboardInterrupt):
            # Secondary diagnostic faults must never mask the original failure.
            pass


def exception_diagnostic(error):
    try:
        record = getattr(error, "run_diagnostic", None)
        if isinstance(record, dict):
            json.dumps(record, ensure_ascii=False, allow_nan=False).encode("utf-8")
            return {"run_diagnostic": record}
    except (Exception, KeyboardInterrupt):
        pass
    return {}
