#!/usr/bin/env python3
"""note_kit.py — note-kit 的跨平台 Python 启动器（Windows 也可用）。

用法：
    python tools/note_kit.py where
    python tools/note_kit.py extract notes.md -o work
    python tools/note_kit.py validate notes-v2/notes.md -o notes-v2/validate.json
    python tools/note_kit.py gate notes-v2/notes.md --report notes-v2/validate.json

与 tools/note-kit (bash) 子命令相同。bash 版本还负责选择 DSH 自带 Python；
本脚本用当前解释器。`note-kit` 仍推荐在 macOS/Linux 上用。
"""

from __future__ import annotations

import importlib
import shutil
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
KIT = TOOLS.parent
SUB = {
    "extract": "extract.py",
    "chunk": "chunk.py",
    "figures": "figure_metrics.py",
    "figure-metrics": "figure_metrics.py",
    "render": "render_figure.py",
    "render-figure": "render_figure.py",
    "assemble": "assemble.py",
    "validate": "validate.py",
    "gate": "gate.py",
    "status": "state.py",
    "reports": "reports.py",
    "audit": "prompt_audit.py",
}


def _where() -> int:
    print(f"工具包: {KIT}")
    print(f"Python: {sys.executable} ({sys.version.split()[0]})")
    ok = True
    for mod, why in (("PIL", "图检与门禁"), ("docx", "docx 输入"),
                     ("pptx", "pptx 输入"), ("openpyxl", "xlsx（可选）")):
        try:
            importlib.import_module(mod)
            print(f"  OK    {mod:<10} {why}")
        except ImportError:
            print(f"  缺失  {mod:<10} {why}")
            if mod != "openpyxl":
                ok = False
    try:
        sys.path.insert(0, str(TOOLS))
        from render_figure import find_chrome  # type: ignore
        print(f"  OK    Chrome     {find_chrome()}")
    except Exception:  # noqa: BLE001
        print("  缺失  Chrome     出图需要，可用 DSH_CHROME=<路径> 指定")
    return 0 if ok else 1


def _themes(dest: str | None) -> int:
    import shutil as _sh
    d = Path(dest or "themes")
    d.mkdir(parents=True, exist_ok=True)
    for f in (KIT / "templates/themes").glob("*.css"):
        _sh.copy2(f, d / f.name)
    print(f"主题已复制到 {d}/（base.css + concept/flow/compare）")
    return 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("help", "-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "where":
        return _where()
    if cmd == "themes":
        return _themes(rest[0] if rest else None)
    if cmd == "version":
        print("note-kit 2.0.0 (schema 1, ruleset 2026-12-27.2)")
        return 0
    if cmd not in SUB:
        print(f"未知子命令: {cmd}\n可用: where | {' | '.join(sorted(SUB))} | themes | version",
              file=sys.stderr)
        return 2
    target = TOOLS / SUB[cmd]
    sys.path.insert(0, str(TOOLS))
    sys.argv = [str(target)] + rest
    import runpy
    runpy.run_path(str(target), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
