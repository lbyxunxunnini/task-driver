#!/usr/bin/env bash
# 从工作区生成运行包，不提交或上传。
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/release_checks/metadata.sh
PACKAGE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/task-driver-package-XXXXXX")"

python3 - "$PACKAGE_DIR" <<'PY'
from pathlib import Path
import shutil
import subprocess
import sys

destination = Path(sys.argv[1])
files = [Path(name) for name in (
    'SKILL.md', 'VERSION.md', 'scripts/workflow_control.py', 'scripts/discussion_record.py',
)]
files.extend(sorted(Path('references').glob('*.md')))
subprocess.run(['git', 'ls-files', '--error-unmatch', '--', 'README.md', *files],
               stdout=subprocess.DEVNULL, check=True)
for source in files:
    if source.is_symlink() or source.name.startswith('.'):
        sys.exit(f'Unexpected runtime file: {source}')
    target = destination / source
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)

# 入口必须能在首次技能加载之前生效。只生成可选片段，不写入用户项目。
readme = Path('README.md').read_text(encoding='utf-8')
intro = readme.split('### Codex 项目接入\n', 1)[1]
entry = intro.split('```markdown\n', 1)[1].split('\n```', 1)[0]
(destination / 'references/codex-entry.md').write_text(entry.strip() + '\n', encoding='utf-8')

# 复用仓库使用说明，保留运行文档引用的章节及锚点。
sections = readme.split('\n## ')
keep = {'30 秒选择器', '能力边界与环境适配', '使用方式', '最短完整流程', '当前版本'}
parts = [sections[0]] + [s for s in sections[1:] if s.splitlines()[0] in keep]
(destination / 'README.md').write_text('\n## '.join(parts).rstrip() + '\n', encoding='utf-8')
PY

bash scripts/check-contracts.sh --package "$PACKAGE_DIR"
python3 -B -m unittest discover -s tests/workflow-control
(
  cd "$PACKAGE_DIR"
  python3 -B scripts/workflow_control.py intake --json '{"goal":"整理一份可打印的报告"}'
  python3 -B scripts/discussion_record.py --help >/dev/null
)
printf 'package ready: %s\n' "$PACKAGE_DIR"
