#!/usr/bin/env bash
# 把审查 Skill 复制到 WorkBuddy 用户级技能目录（macOS / Linux / Git Bash）
# 用法：bash install/install-skill.sh
set -eu
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$REPO/skills/review"
DEST="$HOME/.workbuddy/skills/reviews"

echo "源  : $SRC"
echo "目标: $DEST"
[ -d "$SRC" ] || { echo "找不到源目录 $SRC" >&2; exit 1; }
mkdir -p "$DEST/reference"
cp "$SRC/SKILL.md" "$DEST/SKILL.md"
[ -f "$SRC/reference/api-names.md" ] && cp "$SRC/reference/api-names.md" "$DEST/reference/api-names.md"
echo "已复制 SKILL.md 与 reference/api-names.md 到 $DEST"

# 写仓库指针：SKILL.md 的 scripts/ / rules/ / tests/ / .review/ 相对路径
# 仍以仓库根为基准，不复制这些文件到技能目录（避免规则/schema 双重事实来源）。
# Git Bash 下把 REPO 转成 Windows 路径，供 Windows 原生工具读取。
POINTER_REPO="$REPO"
if command -v cygpath >/dev/null 2>&1; then
  case "$REPO" in
    /?/*) POINTER_REPO="$(cygpath -w "$REPO")" ;;
  esac
fi
# cygpath -w 产出 C:\Users\... 含反斜杠，直接塞进 JSON 字符串会是非法转义
# （如 \U）。Windows 工具同样接受正斜杠路径 C:/Users/...，且正斜杠天然是合法
# JSON，因此统一把反斜杠转正斜杠，比转义成 \\ 更稳（不依赖 MSYS 是否自动转换）。
JSON_REPO="${POINTER_REPO//\\//}"
cat > "$DEST/_repo-pointer.json" <<EOF
{
  "repoRoot": "$JSON_REPO",
  "note": "SKILL.md 中的所有相对路径以此 repoRoot 为基准解析；rules/scripts/schema 不随技能目录复制。"
}
EOF
echo "已写入仓库指针 $DEST/_repo-pointer.json"

PROMPT="$REPO/install/START_PROMPT.txt"
cat > "$PROMPT" <<'EOF'
请加载仓库 skills/review/SKILL.md（含 reference/api-names.md）作为审查 Skill，并说"按这个执行"。
之后我会给出工程路径，请按 inspect → plan → await_confirm → apply → verify 走；
到 await_confirm 必须停下等我本人批准，不得自行写入工程。
EOF
echo "DSH 新窗口启动提示词已写入：$PROMPT"
echo "下一步（正式安装步骤）：python install/selftest.py --run-tests，输出 ok:true 才算装好。"
echo "注意：DSH 是否自动扫描技能目录未确认；若未自动加载，请在新窗口粘贴 START_PROMPT.txt 的内容。"
