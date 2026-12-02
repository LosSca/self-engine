"""仓库整洁约束：根目录不许堆临时脚本，单文件不许无限长。

这些规则是给人和 AI 省检索成本的：根目录每多一个 `_probe_*.py`，之后每次
找文件都要先绕开它；一个文件长到两三千行，读它的人（和模型）就得一次吞下
全部上下文。约束写进测试，才不会在下一次"先放这里回头再收"时悄悄失效。

现有最大文件是 backend/app/services/text_action_parser.py（1291 行）与
frontend/src/components/WorldStudio.jsx（1005 行），上限留了一点余量，但新
文件一旦超过就该按职责拆开，而不是把上限往上调。

一次性实验输出放 docs/archive/raw/（已 gitignore），临时脚本放仓库外，
需要留档的放 E:\se\_archive\<日期>\，都不进这个仓库。
"""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_APP = REPO_ROOT / "backend" / "app"
FRONTEND_SRC = REPO_ROOT / "frontend" / "src"
DOCS = REPO_ROOT / "docs"

MAX_BACKEND_LINES = 1400
MAX_FRONTEND_LINES = 1050

#: 仓库根只允许这些文件；其余（探针、调试、提交辅助脚本）放在仓库外。
ROOT_ALLOWED = {
    ".env",
    ".env.example",
    ".gitignore",
    "AGENTS.md",
    "CHANGELOG.md",
    "LICENSE",
    "README.md",
    "install.bat",
    "install.sh",
    "launch.py",
    "start.bat",
}

#: 不扫的目录：依赖、构建产物、虚拟环境与归档的原始输出。
SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    "target",
    ".pytest_cache",
    "archive",
}


def _line_count(path: Path) -> int:
    with path.open("r", encoding="utf-8", errors="ignore") as handle:
        return sum(1 for _ in handle)


def _walk(root: Path, suffixes: tuple[str, ...]) -> list[Path]:
    out: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix not in suffixes:
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        out.append(path)
    return out


def test_repo_root_holds_no_scratch_scripts():
    offenders = []
    for path in REPO_ROOT.iterdir():
        if not path.is_file():
            continue
        name = path.name
        if name in ROOT_ALLOWED or name.endswith(".log"):
            continue
        offenders.append(name)
    assert not offenders, (
        "仓库根目录只放项目文件；这些临时文件请移到仓库外（需要留档就放 "
        f"E:\\se\\_archive\\<日期>\\）：{sorted(offenders)}"
    )


def test_backend_modules_stay_under_the_line_cap():
    offenders = [
        (path.relative_to(REPO_ROOT).as_posix(), _line_count(path))
        for path in _walk(BACKEND_APP, (".py",))
        if _line_count(path) > MAX_BACKEND_LINES
    ]
    offenders.sort(key=lambda item: -item[1])
    assert not offenders, (
        f"backend/app 单文件上限 {MAX_BACKEND_LINES} 行，按职责拆分后再提交：{offenders}"
    )


def test_frontend_modules_stay_under_the_line_cap():
    offenders = [
        (path.relative_to(REPO_ROOT).as_posix(), _line_count(path))
        for path in _walk(FRONTEND_SRC, (".js", ".jsx", ".ts", ".tsx"))
        if _line_count(path) > MAX_FRONTEND_LINES
    ]
    offenders.sort(key=lambda item: -item[1])
    assert not offenders, (
        f"frontend/src 单文件上限 {MAX_FRONTEND_LINES} 行，按职责拆分后再提交：{offenders}"
    )


def test_one_off_experiment_output_stays_out_of_docs():
    offenders = [
        path.name
        for path in DOCS.iterdir()
        if path.name.endswith("_ab")
    ]
    assert not offenders, (
        "docs/ 顶层只放正式文档；一次性 A/B 原始输出放 docs/archive/raw/（已 gitignore）："
        f"{sorted(offenders)}"
    )


def test_archive_raw_stays_ignored():
    ignored = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "docs/archive/raw/" in ignored, (
        "docs/archive/raw/ 必须留在 .gitignore 里：原始输出可以重新生成，不进版本库"
    )
