#!/bin/bash
# 一次性任务：跑完「好赛雷切片」全量口播文案，跑完自己从 launchd 摘掉。
# 由 ~/Library/LaunchAgents/com.zhangyajun.haosailei.asr.plist 在 23:40 拉起。
set -u

PROJ=/Users/zhangyajun/Documents/project/video2text
LABEL=com.zhangyajun.haosailei.asr
LOG="$PROJ/logs/full_asr_$(date +%Y%m%d).log"

# launchd 给的 PATH 很干净，yt-dlp / ffmpeg / python3 都要显式带上
export PATH="/Library/Frameworks/Python.framework/Versions/3.9/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export KMP_DUPLICATE_LIB_OK=TRUE
export OMP_NUM_THREADS=4

cd "$PROJ" || { echo "[wrapper] 进不去项目目录" >> "$LOG"; exit 1; }
echo "[wrapper] 开始 $(date '+%F %T')" >> "$LOG"

# caffeinate -i 防空闲休眠、-s 防系统睡眠（仅接电源时有效）
caffeinate -i -s python3 -u scripts/batch_asr_haosailei.py --all >> "$LOG" 2>&1
rc=$?
echo "[wrapper] 结束 $(date '+%F %T') 退出码 $rc" >> "$LOG"

# 一次性：跑完就把自己摘掉，明晚不会再跑
launchctl bootout "gui/$(id -u)/$LABEL" >> "$LOG" 2>&1
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "[wrapper] 定时任务已摘除（一次性，不重复）" >> "$LOG"
