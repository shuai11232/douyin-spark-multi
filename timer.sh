#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
umask 077
if [[ $# -eq 1 && "$1" == "stop" ]]; then
    systemctl --user disable --now douyin-spark.timer
    exit
fi
valid_clock() {
    [[ "$1" =~ ^([01][0-9]|2[0-3]):[0-5][0-9]$ ]]
}
clock_minutes() {
    echo $(( 10#${1:0:2} * 60 + 10#${1:3:2} ))
}
at="${1-20:00}"
if (( $# > 2 )) || ! valid_clock "$at" || { (( $# == 2 )) && ! valid_clock "$2"; }; then
    echo '用法：bash timer.sh 20:00（固定）或 bash timer.sh 08:00 10:00（随机）或 bash timer.sh stop' >&2
    exit 1
fi
delay=0
schedule="$at"
if (( $# == 2 )); then
    start_min=$(clock_minutes "$at")
    end_min=$(clock_minutes "$2")
    if (( end_min <= start_min )); then
        echo '请使用同一天的时间范围，结束时间必须晚于开始时间。' >&2
        exit 1
    fi
    delay=$(( (end_min - start_min) * 60 ))
    schedule="$at-$2 (random)"
fi
if ! [[ "$PWD" =~ ^/[a-zA-Z0-9_./-]+$ ]]; then
    echo '定时服务请使用仅含英文、数字、下划线、点和短横线的目录。' >&2
    exit 1
fi
.venv/bin/python spark.py ready
unit="$HOME/.config/systemd/user"
mkdir -p "$unit"
cat > "$unit/douyin-spark.service" <<EOF
[Unit]
Description=Douyin daily personal chat
[Service]
Type=oneshot
WorkingDirectory=$PWD
ExecStart=$PWD/.venv/bin/python $PWD/spark.py run
UMask=0077
Environment=PYTHONUTF8=1
TimeoutStartSec=10min
EOF
cat > "$unit/douyin-spark.timer" <<EOF
[Unit]
Description=Daily chat $schedule China time
[Timer]
OnCalendar=*-*-* ${at}:00 Asia/Shanghai
RandomizedDelaySec=${delay}s
AccuracySec=1us
Persistent=false
[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemctl --user enable douyin-spark.timer
systemctl --user restart douyin-spark.timer
if (( delay )); then
    echo "已设置每天北京时间 $at 至 $2 随机启动一次，再按名单顺序发送。"
else
    echo "已设置每天北京时间 $at 启动一次。"
fi
systemctl --user list-timers douyin-spark.timer --no-pager
if [[ "$(loginctl show-user "$(id -un)" -p Linger --value || true)" != yes ]]; then
    echo '注意：请执行 sudo loginctl enable-linger "$(id -un)" 以便 SSH 退出后继续定时运行。'
fi
