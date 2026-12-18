#!/bin/sh
# Digital Dropkick | Start with /bin/sh Mac-Check.sh
# Local, screen-only queries. No privileged commands, files, uploads or pings.
PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH
LC_ALL=C
export LC_ALL
if [ "$(uname -s)" != Darwin ]; then
    printf '%s\n' 'This check requires macOS.' >&2
    exit 2
fi
show() { printf '%-26s %s\n' "$1" "${2:-unavailable}"; }
printf '%s\n' 'DIGITAL DROPKICK   /   Mac bench check' 'Screen only. Empty or blocked results appear as unavailable.'
show 'macOS' "$(sw_vers -productVersion 2>/dev/null)"
show 'Build' "$(sw_vers -buildVersion 2>/dev/null)"
if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ]; then
    show 'Processor' 'Apple silicon'
else
    show 'Reported architecture' "$(uname -m)"
fi
show 'Memory' "$(sysctl -n hw.memsize 2>/dev/null | awk '$1>0 {printf "%.1f GiB", $1/1073741824}')"
show 'Uptime' "$(sysctl -n kern.boottime 2>/dev/null | awk -v now="$(date +%s)" -F '[=,]' '/sec =/ && $2+0>0 {printf "%.1f hours", (now-$2)/3600}')"
show 'Startup filesystem' "$(df -k / 2>/dev/null | awk 'NR==2 && $2>0 {printf "%.1f GiB free of %.1f GiB", $4/1048576, $2/1048576}')"
show 'FileVault' "$(fdesetup status 2>/dev/null | awk '/^FileVault is (On|Off)/ {print $3; exit}')"
show 'Power' "$(pmset -g batt 2>/dev/null | awk -F "'" 'NR==1 && ($2=="AC Power" || $2=="Battery Power" || $2=="UPS Power") {print $2}')"
show 'Battery charge' "$(pmset -g batt 2>/dev/null | awk 'match($0,/[0-9]+%/) {print substr($0,RSTART,RLENGTH); exit}')"
show 'IPv4 default interface' "$(route -n get default 2>/dev/null | awk '/interface:/ && $2 ~ /^[a-z]+[0-9]+$/ {print $2; exit}')"
show 'DNS entries (all scopes)' "$(scutil --dns 2>/dev/null | awk '/^DNS configuration/ {ok=1} /nameserver\[/ {n++} END {if (ok) print n+0}')"
printf '%s\n' 'APFS space can be shared. A desktop Mac may have no battery.' 'A route does not prove Internet access. Confirm backups before repairs.' 'Open REPAIR-DESK.html for Recovery, First Aid and Apple Diagnostics.'
