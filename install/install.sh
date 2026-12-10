#!/usr/bin/env bash
# 一键安装（macOS / Linux / Git Bash）
# 用法：bash install/install.sh
# 做什么：探测 node 与 lceda-pro 路径 → 下载两个嘉立创官方 Skill → doctor 自检 → 生成 env.json
# 不做什么：不装 lceda-pro 客户端（必须用户自己安装并登录）、不改工程。

set -u
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS="$REPO/tools"
ENV_JSON="$REPO/env.json"

echo "== 1/4 探测工具路径 =="
find_exe() {
  local name="$1"
  command -v "$name" 2>/dev/null && return 0
  local roots=("$HOME/.nvm" "/usr/local" "/opt" "${LCEDA_PRO_DIR:-}" "${NODE_EXE_DIR:-}")
  for root in "${roots[@]}"; do
    [ -n "$root" ] && [ -d "$root" ] || continue
    local hit
    hit="$(find "$root" -maxdepth 6 -type f -name "$name" -print -quit 2>/dev/null)"
    [ -n "$hit" ] && { echo "$hit"; return 0; }
  done
  return 1
}

NODE_EXE="$(find_exe node)" || { echo "未找到 node；请装 Node.js >=18 或设 NODE_EXE_DIR" >&2; }
CLI_EXE="$(find_exe lceda-pro)" || { echo "未找到 lceda-pro；请安装嘉立创 EDA 专业版 >=4.1.116 并登录" >&2; }
echo "node    : ${NODE_EXE:-未找到}"
echo "lceda   : ${CLI_EXE:-未找到}"

echo "== 2/4 下载官方 Skill =="
mkdir -p "$TOOLS"
for spec in \
  "easyeda-cli|https://github.com/easyeda/easyeda-cli-skill" \
  "easyeda-eprj3|https://github.com/easyeda/easyeda-eprj3-skill" \
  "easyeda-format|https://github.com/easyeda/easyeda-format-skill"; do
  name="${spec%%|*}"; url="${spec#*|}"
  if [ -d "$TOOLS/$name" ]; then
    echo "$name: 已存在，跳过"
  else
    echo "$name: git clone $url"
    git clone --depth 1 "$url" "$TOOLS/$name" || \
      echo "警告：$name 下载失败（网络？），请手动放到 tools/$name" >&2
  fi
done

echo "== 3/4 doctor 自检 =="
DOCTOR_OK=false
if [ -n "${CLI_EXE:-}" ]; then
  doctor_out="$("$CLI_EXE" doctor 2>&1)"
  "$CLI_EXE" mode query
  if printf '%s' "$doctor_out" | grep -q '"ok"[[:space:]]*:[[:space:]]*true' && \
     printf '%s' "$doctor_out" | grep -q '"connected"[[:space:]]*:[[:space:]]*true'; then
    DOCTOR_OK=true
    echo "doctor: ok=true / connected=true，客户端连接正常"
  else
    echo "警告：doctor 未返回 ok/connected 均为 true，客户端可能未登录或版本不匹配。" >&2
    printf '%s\n' "$doctor_out" >&2
  fi
else
  echo "跳过 doctor：客户端未找到"
fi

echo "== 4/4 写 env.json =="
# python3 可能不存在（如某些 Windows Git Bash）；缺失时明确报错退出，不静默跳过。
if command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN=python3
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN=python
else
  echo "错误：未找到 python3 / python，无法生成 env.json，请先安装 Python 3。" >&2
  exit 1
fi

# Git Bash 下 $REPO 形如 /c/... ，Windows 原生 Python 不认 POSIX 路径；
# 用 cygpath -w 转成 C:\\... 再写进 env.json。非 Git Bash 保持原样。
BRIDGE_TOOLS="$TOOLS"
if command -v cygpath >/dev/null 2>&1; then
  case "$TOOLS" in
    /?/*) BRIDGE_TOOLS="$(cygpath -w "$TOOLS")" ;;
  esac
fi

"$PYTHON_BIN" - "$NODE_EXE" "$CLI_EXE" "$BRIDGE_TOOLS" "$ENV_JSON" "$DOCTOR_OK" <<'PY'
import json, sys
node, client, tools, out, doctor_ok = sys.argv[1:6]
obj = {
    "node": node or None,
    "client": client or None,
    "bridge": "%s/easyeda-eprj3/scripts/eda.js" % tools if node else None,
    "skillsDir": tools,
    "doctorOk": doctor_ok == "true",
}
with open(out, "w", encoding="utf-8") as f:
    json.dump(obj, f, ensure_ascii=False, indent=2)
print("已写入 %s" % out)
PY

echo "下一步：按 README 第二层加载审查 Skill（install/install-skill.sh 可自动复制到 WorkBuddy 技能目录）"
