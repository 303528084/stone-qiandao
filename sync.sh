#!/usr/bin/env bash
# stone-qiandao 技能同步：首次 clone，之后每次 pull 到最新。
# 用法：
#   bash sync.sh                # 装到 ~/.agents/skills/stone-qiandao
#   bash sync.sh /path/stone-qiandao
#   bash sync.sh --check        # 只比对本地与远端，不改动
set -euo pipefail

REPO="${REPO:-https://github.com/303528084/stone-qiandao.git}"
BRANCH="${BRANCH:-master}"
TARGET="${1:-$HOME/.agents/skills/stone-qiandao}"
CHECK=0
if [ "${1:-}" = "--check" ]; then TARGET="${2:-$HOME/.agents/skills/stone-qiandao}"; CHECK=1; fi

if [ -d "$TARGET/.git" ]; then
  echo "[i] 已存在 Git 仓库：$TARGET"
  git -C "$TARGET" fetch origin "$BRANCH" -q
  local_rev=$(git -C "$TARGET" rev-parse HEAD)
  remote_rev=$(git -C "$TARGET" rev-parse "origin/$BRANCH")
  if [ "$CHECK" = "1" ]; then
    if [ "$local_rev" = "$remote_rev" ]; then echo "[√] 已是最新：${local_rev:0:7}"
    else echo "[!] 落后远端：本地 ${local_rev:0:7} / 远端 ${remote_rev:0:7}"; fi
    exit 0
  fi
  git -C "$TARGET" pull --ff-only origin "$BRANCH" -q
  after=$(git -C "$TARGET" rev-parse HEAD)
  if [ "$local_rev" = "$after" ]; then echo "[√] 已是最新：${after:0:7}"
  else echo "[√] 已更新 ${local_rev:0:7} -> ${after:0:7}"; fi
  exit 0
fi

if [ -e "$TARGET" ]; then
  echo "目标目录已存在但不是 Git 仓库：$TARGET" >&2
  echo "请先挪走或换个目标路径，避免覆盖你改动过的副本。" >&2
  exit 1
fi

mkdir -p "$(dirname "$TARGET")"
echo "[i] 首次安装到：$TARGET"
git clone --depth 1 --branch "$BRANCH" "$REPO" "$TARGET" -q
echo "[√] 完成，当前版本：$(git -C "$TARGET" rev-parse --short HEAD)"
echo "[i] SKILL.md：$TARGET/SKILL.md"