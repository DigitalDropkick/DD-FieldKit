#!/bin/bash
# User session only. Read metadata and write reports only under the chosen case folder.
set -eu -o pipefail
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin LC_ALL=C
base=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
clock(){ date -u +%Y-%m-%dT%H:%M:%SZ; }
cleanrow(){
    printf '%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" "$5" |
        awk -F '\t' 'NF==5 {for(i=1;i<=5;i++){gsub(/[[:cntrl:]]/," ",$i);if($i~/^[=+@-]/)$i="\\x27" $i; printf "%s%s",substr($i,1,170),(i==5?ORS:FS)}}'
}
journal(){ cleanrow "$(clock)" Action "$1" "$2" 'Operator session' >> "$folder/Actions.tsv"; }
row(){ cleanrow "$now" "$1" "$2" "$3" "$4"; }
remote(){
    # Only matched family names leave this pipeline.
    awk -F '\t' -v at="$now" -v src="$1" 'NR==FNR{patterns[$1]=$2;next}
    {v=tolower($0);gsub(/[^a-z0-9]/,"",v);for(label in patterns)
    if(v ~ patterns[label] && !seen[label]++)print at "\tRemote\t" label "\tName match / verify use and owner\t" src}' "$base/remote.tsv" -
}
inventory(){
    local dir=$1 label=$2 pat=$3 f nm modified when count=0 skipped=0
    if [[ ! -d $dir || ! -r $dir || ! -x $dir || -L $dir ]];then row Coverage "$label" 'Missing, redirected or inaccessible' Directory;return;fi
    # Only trusted constant globs reach this loop.
    # shellcheck disable=SC2231
    for f in "$dir"/$pat "$dir"/*/$pat;do
        [[ -e $f && ! -L $f && ! -L ${f%/*} ]] || continue
        if [[ $label == *launch* && ${f%/*} != "$dir" ]];then continue;fi
        nm=${f##*/}
        [[ $nm != *$'\n'* && $nm != *$'\t'* ]] || { skipped=$((skipped+1));continue; }
        count=$((count+1))
        if [[ $count -gt 2500 ]];then row Coverage "$label" 'Partial / 2500 entries reached' Directory;break;fi
        if [[ $pat == '*.app' ]];then row Installed "$nm" 'Present' "$label";else row Startup "$nm" 'Present' "$label";fi
        if modified=$(stat -f '%m' "$f" 2>/dev/null);then
            if [[ $modified -ge $since ]];then
                when=$(date -u -r "$modified" +%Y-%m-%dT%H:%M:%SZ)
                cleanrow "$when" Change "$nm" 'Modified / verify install date' "$label"
            fi
        else skipped=$((skipped+1));fi
    done
    row Coverage "$label" "Read $count entries / skipped $skipped" Directory
}
control(){
    local name=$1 val
    shift
    if val=$("$@" 2>&1);then
        val=$(printf '%s' "$val" | head -c 160 | tr '\r\n\t' '   ')
        row Control "$name" "$val" 'macOS'
    else row Coverage "$name" 'Unavailable / check manually' 'macOS';fi
}
history(){
    local input
    input=/Library/Receipts/InstallHistory.plist
    if [[ ! -r $input ]];then row Coverage 'Install history' 'Unavailable' InstallHistory;return;fi
    if ! plutil -convert xml1 -o - "$input" 2>/dev/null |
    awk -v since="$cutoff" -v now="$now" '
    /<dict>/{dt="";name="";field=""}
    /<key>date<\/key>/{field="date";next}
    /<key>displayName<\/key>/{field="name";next}
    /<key>/{field=""}
    field=="date" && /<date>/ {gsub(/.*<date>|<\/date>.*/,"");dt=$0;field=""}
    field=="name" && /<string>/ {gsub(/.*<string>|<\/string>.*/,"");gsub(/[[:cntrl:]]/," ");name=substr($0,1,150);field=""}
    /<\/dict>/ && name!="" && dt!="" {
      n++;if(dt>=since && ++m<=1700){if(name~/^[=+@-]/)name=" " name;print dt "\tInstall\t" name "\tInstallation record\tInstallHistory"}
      dt="";name=""}
    END{print now "\tCoverage\tInstall history\t" (n==0?"No readable entries":n " records reviewed") (m>1700?" / capped":"") "\tInstallHistory"}';then
        row Coverage 'Install history' 'Partial or unreadable' InstallHistory
    fi
}
snapshot(){
    row Snapshot macOS "$days day lookback / UTC" 'Current user and system'
    control 'Product version' sw_vers -productVersion
    control 'Build' sw_vers -buildVersion
    control 'Gatekeeper' spctl --status
    control 'FileVault' fdesetup status
    control 'System Integrity Protection' csrutil status
    control 'Application firewall' /usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate
    if ps -A -o comm= 2>/dev/null | remote 'Running process';then row Coverage 'Process names' 'Read / match list only' macOS;else row Coverage Processes 'Partial or denied' macOS;fi
    if pkgutil --pkgs 2>/dev/null | remote 'Installer receipt';then row Coverage Receipts 'Read / match list only' macOS;else row Coverage Receipts 'Partial or denied' macOS;fi
    inventory /Applications 'Applications' '*.app'
    inventory "$HOME/Applications" 'User applications' '*.app'
    inventory /Library/LaunchAgents 'System launch agents' '*.plist'
    inventory /Library/LaunchDaemons 'System launch daemons' '*.plist'
    inventory "$HOME/Library/LaunchAgents" 'User launch agents' '*.plist'
    inventory /Library/Extensions 'Legacy extensions' '*.kext'
    inventory /Library/SystemExtensions 'System extensions' '*.systemextension'
    history
    row Coverage 'Privacy grants and Sharing settings' 'Manual review required / use the menu' macOS
}
report(){
    [[ $n -gt 0 ]] || return 0
    local line last
    last=$(printf 'Scan-%03d.tsv' "$n")
    while IFS= read -r line || [[ -n $line ]];do
        case "$line" in
            @FIRST@) base64 < "$folder/Scan-001.tsv" | tr -d '\n'; printf '\n';;
            @LAST@) base64 < "$folder/$last" | tr -d '\n';printf '\n';;
            @ACTIONS@) base64 < "$folder/Actions.tsv" | tr -d '\n';printf '\n';;
            @CASE@) printf '%s\n' "${folder##*/}";;
            *) printf '%s\n' "$line";;
        esac
    done < "$base/Report.template.html" > "$folder/Report.html"
    (cd "$folder" && shasum -a 256 Actions.tsv Report.html Scan-*.tsv > SHA256SUMS)
}
sweep(){
    local file result matches
    n=$((n+1))
    file=$(printf 'Scan-%03d.tsv' "$n")
    [[ ! -e "$folder/$file" && ! -L "$folder/$file" ]] || exit 1
    journal "Sweep $n" Started
    printf 'Inspecting apps, startup entries, protections and installation history...\n'
    now=$(clock);since=$(($(date +%s)-days*86400));cutoff=$(date -u -r "$since" +%Y-%m-%dT%H:%M:%SZ)
    snapshot > "$folder/$file"
    matches=$(awk -F '\t' '$2=="Installed"||$2=="Startup"||$2=="Install"{print $3}' "$folder/$file" |
      remote 'App, startup item or receipt')
    if [[ -n $matches ]];then printf '%s\n' "$matches" >> "$folder/$file";fi
    result=$(shasum -a 256 < "$folder/$file" | awk '{print $1}')
    journal "Sweep $n" "Saved SHA-256 $result"
    report
    printf 'Saved Report.html. Check Coverage for missing sources.\n'
}
manual(){
    local state answer
    journal "$1" 'Started / operator'
    report
    printf 'Perform the authorized work. No other window is monitored.\n'
    read -r -p 'Result [d] Complete [p] Partial [f] Failed [c] Cancelled  ' answer
    case "$answer" in
        D|d)state='Reported complete';; P|p)state='Reported partial';; F|f)state='Reported failed';;
        C|c)state='Cancelled';; *)state='Unconfirmed';;
    esac
    journal "$1" "$state"
}
review(){
    journal "$1" 'Requested'
    if open "$2";then journal "$1" 'Open request sent';manual "$1";else journal "$1" 'Open failed / check manually';fi
}
main(){
    [[ $(uname -s) == Darwin && $EUID -ne 0 ]] || { printf 'Use a Mac desktop session as the signed-in user.\n';exit 1; }
    printf 'Live triage. Preserve evidence first. Software and file names may be sensitive.\n'
    read -r -p 'Type YES to confirm authorized collection on this Mac  ' ok
    [[ $ok == YES ]] || exit 0
    dest=$(osascript -e 'POSIX path of (choose folder with prompt "Select an approved encrypted local case folder outside the toolkit. No cloud sync.")')
    dest=$(cd "$dest" && pwd -P)
    diskinfo=$(diskutil info -plist "$(df -P "$dest" | awk 'END{print $1}')" 2>/dev/null || true)
    vol=$(printf '%s' "$diskinfo" | plutil -extract MountPoint raw - 2>/dev/null || true)
    [[ $vol == /* && ( $dest == "$vol" || $dest == "${vol%/}"/* ) && ! -e $vol/Fieldstation/fieldstation.json && -d $dest && -w $dest && $dest != "$base"* && $dest != /Volumes/Ventoy* ]] || { printf 'Choose a separate case location.\n';exit 1; }
    read -r -p 'Days of history 1-30 [7]  ' days
    days=${days:-7}
    [[ $days =~ ^([1-9]|[12][0-9]|30)$ ]] || exit 1
    folder=$(mktemp -d "$dest/DDK-$(date -u +%Y%m%d-%H%M%S)-XXXXXXXX")
    printf 'Case folder %s\n' "$folder"
    n=0
    journal 'Triage authorized' "$days days / technician confirmation"
    sweep
    while true;do
        printf '1 Report   2 Rescan   3 Sharing   4 Login items   5 Privacy settings\n6 Activity Monitor   7 Isolation   8 Remote software cleanup   9 Account recovery\nB Browser review   M Malware review   E Evidence preserved   V Verify owner access   R Other remediation\nF Closing scan and finish   Q Finish without another scan\n'
        read -r -p 'Choose  ' choice
        case "$choice" in
            1) open "$folder/Report.html" || printf 'Open Report.html in a browser.\n';;
            2) sweep;;
            3) review 'Review Sharing' 'x-apple.systempreferences:com.apple.Sharing-Settings.extension';;
            4) review 'Review Login Items' 'x-apple.systempreferences:com.apple.LoginItems-Settings.extension';;
            5) review 'Review privacy grants' 'x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension';;
            6) review 'Inspect processes' '/System/Applications/Utilities/Activity Monitor.app';;
            7) manual 'Network isolation';;
            8) manual 'Remote software cleanup';;
            9) manual 'Owner account recovery';;
            B|b) manual 'Browser review';;
            E|e) manual 'Evidence preservation';;
            V|v) manual 'Verify owner access';;
            M|m) manual 'Malware review';;
            R|r) manual 'Other authorized remediation';;
            F|f) sweep;journal 'Session closed' 'With comparison';report;break;;
            Q|q) journal 'Session closed' 'No additional scan';report;break;;
            *) printf 'Choose a displayed action.\n';;
        esac
        report
    done
}
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then main;fi
