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

PROMPT="$REPO/install/START_PROMPT.txt"
cat > "$PROMPT" <<'EOF'
请加载仓库 skills/review/SKILL.md（含 reference/api-names.md）作为审查 Skill，并说"按这个执行"。
之后我会给出工程路径，请按 inspect → plan → await_confirm → apply → verify 走；
到 await_confirm 必须停下等我本人批准，不得自行写入工程。
EOF
echo "DSH 新窗口启动提示词已写入：$PROMPT"
echo "注意：DSH 是否自动扫描技能目录未确认；若未自动加载，请在新窗口粘贴 START_PROMPT.txt 的内容。"
