#!/usr/bin/env bash
# 文档结构、必需文件、版本元数据和本地链接检查。
set -euo pipefail
package_dir=""
if [[ $# -gt 0 ]]; then
  [[ $# == 2 && "$1" == --package ]] || { echo "usage: $0 [--package DIR]" >&2; exit 2; }
  package_dir="$(cd "$2" && pwd)"
fi
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

fail() { printf 'check-contracts: %s\n' "$1" >&2; exit 1; }
require_file() { [[ -f "$1" ]] || fail "missing required file: $1"; }
# 检查文件、章节及链接结构。行为判据由对话契约逐项回放。
for file in SKILL.md README.md VERSION.md .skillhub.json CHANGELOG.md references/quick-start.md \
  references/faq.md references/scenarios.md references/templates.md \
  references/analysis.md references/discussion.md references/planning.md references/goals.md \
  references/execution.md references/subagents.md references/verification.md references/review.md references/state-recovery.md; do
  require_file "$file"
done
require_file scripts/workflow_control.py
require_file scripts/discussion_record.py
require_file scripts/build-package.sh
require_file references/workflow-control.md
require_file tests/workflow-control/test_workflow_control.py
for name in explicit-discussion-request discussion-transition plan-with-implementation \
  acceptance-goal-discussion end-to-end-small-case user-acceptance-handoff task-splitting \
  exception-routing retry-strategy-change unified-exception-notice progressive-doc-routing \
  deferred-goal-tools research-and-questioning review-authority-summary \
  exhaustive-discussion discussion-continuity-dedup state-recovery nine-corrections decision-driven-transition routing-control subagent-scheduling \
  progress-anchor addressable-summary design-doc-is-not-plan no-short-circuit-execution \
  single-discussion-record visible-reply-boundary; do
  require_file "tests/dialogue-contracts/$name.md"
done

# 本地路径和标题锚点是真实引用检查；只扫描维护中的文档，不改写历史报告。
check_links() (
cd "$1"
python3 - "$2" <<'PY'
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

runtime = sys.argv[1] == "package"
docs = [Path("SKILL.md"), Path("README.md")]
docs += sorted(Path("references").glob("*.md"))
if not runtime:
    docs += sorted(Path("tests/dialogue-contracts").glob("*.md"))

def prose(text):
    fence = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith((chr(96) * 3, "~" * 3)):
            marker = stripped[0]
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
            continue
        if fence is None:
            yield line

def anchors(path):
    used = {}
    result = set()
    for line in prose(path.read_text(encoding="utf-8")):
        match = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
        if not match:
            continue
        title = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", match.group(1))
        slug = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
        number = used.get(slug, 0)
        used[slug] = number + 1
        result.add(slug if number == 0 else f"{slug}-{number}")
    return result

errors = []
checked = 0
cache = {}
required_sections = {
    "SKILL.md": ("接到任务后的第一步", "不可短路主控", "阶段转换", "展示与确认策略", "完成门槛"),
    "README.md": ("30-秒选择器", "文档导航", "自测"),
    "references/workflow-control.md": (
        "强制入口与失败关闭", "自然语言判断与结构检查", "实际发送核对", "单一记录生成",
        "首次从讨论转入计划", "首次执行的确认顺序", "目标回读与转接", "讨论最终回复",
    ),
    "references/discussion.md": ("回答后的推进", "提问语义复核", "讨论完成门禁"),
    "references/verification.md": ("验证前限定范围", "选择能证明目标的方法"),
    "references/review.md": ("审查发现的范围判断", "独立复核要求", "结论承接"),
    "references/state-recovery.md": ("单一记录与生成视图", "局部插入与恢复", "中断恢复"),
}
if runtime:
    required_sections["README.md"] = ("30-秒选择器", "能力边界与环境适配", "使用方式", "最短完整流程")
for file, sections in required_sections.items():
    path = Path(file)
    cache[path.resolve()] = anchors(path)
    for section in sections:
        if section not in cache[path.resolve()]:
            errors.append(f"{file}: required section missing: {section}")

skill_sections = (
    line for line in prose(Path("SKILL.md").read_text(encoding="utf-8")) if line.startswith("## ")
)
if next(skill_sections, None) != "## 接到任务后的第一步":
    errors.append("SKILL.md: the discussion transition must be the first section")

for doc in docs:
    for line in prose(doc.read_text(encoding="utf-8")):
        for href in re.findall(r"\[[^]\n]+\]\(([^)\n]+)\)", line):
            href = href.strip().strip("<>")
            parsed = urlsplit(href)
            if parsed.scheme or parsed.netloc:
                continue
            target = (doc.parent / unquote(parsed.path)).resolve() if parsed.path else doc.resolve()
            if not target.is_file():
                errors.append(f"{doc}: local link target missing: {href}")
                continue
            if parsed.fragment:
                if target not in cache:
                    cache[target] = anchors(target)
                if unquote(parsed.fragment) not in cache[target]:
                    errors.append(f"{doc}: heading anchor missing: {href}")
            checked += 1

version = Path("VERSION.md").read_text(encoding="utf-8").strip()
markers = re.findall(r"^当前版本：(\S+)\s*$", Path("README.md").read_text(encoding="utf-8"), re.M)
if markers != [version]:
    errors.append("README current version does not match VERSION.md")

if errors:
    print("\n".join(errors), file=sys.stderr)
    sys.exit(1)
print(f"check-contracts: {sys.argv[1]} local links ok ({checked})")
PY
)
check_links "$ROOT_DIR" source
if [[ -n "$package_dir" ]]; then
  [[ -s "$package_dir/references/codex-entry.md" ]] || fail "missing Codex project entry"
  check_links "$package_dir" package
fi

printf 'check-contracts: ok (documentation structure)\n'
