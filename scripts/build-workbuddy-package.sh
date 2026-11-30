#!/usr/bin/env bash
# 构建 WorkBuddy 技能交付 zip；只本地打包，不上传、不提交。
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(tr -d '[:space:]' < "$ROOT_DIR/VERSION.md")"
OUTPUT="${1:-$ROOT_DIR/dist/task-driver-workbuddy-$VERSION.zip}"

python3 - "$ROOT_DIR" "$OUTPUT" <<'PY'
import re
import sys
import zipfile
from pathlib import Path

root = Path(sys.argv[1])
output = Path(sys.argv[2])
version = (root / "VERSION.md").read_text(encoding="utf-8").strip()

skill = root / "SKILL.md"
if not skill.is_file():
    sys.exit("build-workbuddy-package: missing SKILL.md")
text = skill.read_text(encoding="utf-8")
match = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
if not match:
    sys.exit("build-workbuddy-package: SKILL.md has no YAML frontmatter")
frontmatter = match.group(1)


def plain_scalar_errors(source):
    """粗查会导致 YAML 解析失败的普通标量：未加引号且值中含 ': ' 或行尾冒号。
    Python 标准库没有 YAML 解析器，这里只覆盖已经出现过的失败类型。"""
    problems = []
    block_indent = None
    for lineno, line in enumerate(source.splitlines(), start=2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if block_indent is not None:
            if indent > block_indent:
                continue
            block_indent = None
        key = re.match(r"^\s*(?:-\s+)?[A-Za-z_][\w-]*:(?:\s+(.*))?$", line)
        if key:
            value = (key.group(1) or "").strip()
            if re.match(r"^[|>][+-]?$", value):
                block_indent = indent
                continue
        elif line.lstrip().startswith("- "):
            value = line.lstrip()[2:].strip()
        else:
            continue
        if value[:1] in ('"', "'", "[", "{"):
            continue
        if ": " in value or value.endswith(":"):
            problems.append((lineno, line.strip()))
    return problems


problems = plain_scalar_errors(frontmatter)
if problems:
    detail = "; ".join(f"line {lineno}: {snippet}" for lineno, snippet in problems)
    sys.exit("build-workbuddy-package: frontmatter has a plain scalar containing ': ' "
             f"that will fail YAML parsing -> {detail}")

required = ("name", "display_name", "display_name_en", "description",
            "description_zh", "description_en", "version", "author")
for field in required:
    if not re.search(r"^" + re.escape(field) + r":\s*\S+", frontmatter, re.M):
        sys.exit(f"build-workbuddy-package: missing frontmatter field: {field}")
skill_version = re.search(r"^version:\s*(\S+)", frontmatter, re.M).group(1)
if skill_version != version.lstrip("v"):
    sys.exit(f"build-workbuddy-package: version mismatch {version} / {skill_version}")

files = [Path("SKILL.md")]
files += sorted(path.relative_to(root) for path in (root / "references").glob("*.md"))
files += [Path("scripts/workflow_control.py"), Path("scripts/discussion_record.py")]
files += sorted(path.relative_to(root) for path in (root / "templates").glob("*.md"))
for relative in files:
    if not (root / relative).is_file() or ".." in relative.parts or relative.is_absolute():
        sys.exit(f"build-workbuddy-package: invalid package entry: {relative}")

output.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
    for relative in files:
        archive.write(root / relative, arcname=relative.as_posix())
print(f"build-workbuddy-package: {output} ({len(files)} files)")
PY
