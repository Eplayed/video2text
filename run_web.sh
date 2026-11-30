#!/bin/bash
# video2text Web 管理面板启动脚本
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR" || exit 1

# launchd 已托管本服务（~/.LaunchAgents/com.zhangyajun.v2t-web.plist）。
# 直接 python3 起第二个实例会撞端口退出，launchd 再每 15 秒重试一次，
# err.log 曾累计 26,304 次 "Address already in use"。托管时统一走 kickstart。
LABEL="com.zhangyajun.v2t-web"
if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
  echo "🔄 launchd 正在托管 ${LABEL}，改用 kickstart 重启（不再手工起第二个实例）"
  exec launchctl kickstart -k "gui/$(id -u)/$LABEL"
fi

if lsof -nP -i :15801 -sTCP:LISTEN -t >/dev/null 2>&1; then
  echo "❌ 15801 已被占用（PID $(lsof -nP -i :15801 -sTCP:LISTEN -t | head -1)），先停掉它再启动"
  exit 1
fi

echo "🎬 video2text Web 面板"
echo "   端口: 15801"
echo "   打开: http://127.0.0.1:15801"
echo ""
python3 web/app.py
