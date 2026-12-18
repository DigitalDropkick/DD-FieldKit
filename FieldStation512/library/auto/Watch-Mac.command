#!/bin/sh
# FieldStation | Interactive login-session watcher for a trusted Mac.
# Run the reviewed copy stored on this Mac. Ctrl+C stops this session.
PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH
LC_ALL=C
export LC_ALL
[ "$(uname -s)" = Darwin ] || { echo 'macOS is required.' >&2; exit 2; }
expected='@DIGEST@'
root=/Volumes/Ventoy
page="$root/OPEN-TOOLS.html"
is_match() {
    [ -d "$root" ] && [ ! -L "$root" ] && [ -f "$page" ] && [ ! -L "$page" ] || return 1
    info=$(/usr/sbin/diskutil info -plist "$root" 2>/dev/null) || return 1
    fs=$(printf '%s' "$info" | /usr/bin/plutil -extract FilesystemType raw -o - - 2>/dev/null) || return 1
    bus=$(printf '%s' "$info" | /usr/bin/plutil -extract BusProtocol raw -o - - 2>/dev/null) || return 1
    mp=$(printf '%s' "$info" | /usr/bin/plutil -extract MountPoint raw -o - - 2>/dev/null) || return 1
    [ "$mp" = "$root" ] && [ "$bus" = USB ] || return 1
    case "$fs" in exfat|ExFAT|exFAT) ;; *) return 1 ;; esac
    [ "$(/usr/bin/stat -f %z "$page" 2>/dev/null)" = @LENGTH@ ] || return 1
    got=$(/usr/bin/shasum -a 256 "$page" 2>/dev/null) || return 1
    [ "${got%% *}" = "$expected" ]
}
echo 'Digital Dropkick FieldStation | Waiting for /Volumes/Ventoy. Press Control-C to stop.'
seen=no
while :; do
    if [ ! -d "$root" ]; then
        seen=no
    elif [ "$seen" = no ]; then
        sleep 2
        if is_match; then
            if /usr/bin/open "$page"; then
                echo 'Requested the verified tools page. No tool was started.'
            else
                echo 'Unable to open the tools page. Check browser settings.'
            fi
        else
            echo 'Volume or page did not match. Check permissions and verify the library.'
        fi
        seen=yes
    fi
    sleep 3
done
