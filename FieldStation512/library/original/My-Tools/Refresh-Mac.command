#!/bin/bash
# FieldStation | Works with the built-in macOS or Linux Bash. Index names only.
set -eu -o pipefail
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
export LC_ALL=C
cd -P -- "$(dirname -- "$0")"
if [[ -L INDEX.css || ( -e INDEX.css && ! -f INDEX.css ) ]]; then echo 'Unexpected index type. Stopped.'; exit 1; fi
if [[ -e INDEX.css ]]; then
    [[ $(wc -c < INDEX.css) -lt 5000000 ]] && [[ $(cat INDEX.css) =~ ^i\{--ddk-filenames:DDK[A-Za-z0-9+/=]*\}$ ]] || { echo 'Unexpected INDEX.css. Stopped.'; exit 1; }
fi
items=()
for platform in Windows Mac; do
    [[ -d $platform && ! -L $platform ]] || { echo 'Use the original Windows and Mac folders.'; exit 1; }
    for f in "$platform"/*; do
        [[ -f $f && ! -L $f ]] || continue
        case "$f" in */desktop.ini|*/Thumbs.db|*/Icon) continue;; esac
        if [[ $f =~ [[:cntrl:]] ]]; then echo 'Remove control characters from file names.'; exit 1; fi
        items[${#items[@]}]="$f"
    done
done
count=${#items[@]}
(( count <= 3000 )) || { echo 'Use ZIP for multi-file tools. Maximum 3000 files.'; exit 1; }
payload=''
if (( count )); then
    payload=$(printf '%s\n' "${items[@]}" | base64 | tr -d '\r\n')
fi
tmp=$(mktemp './.ddk-index.XXXXXXXX')
printf 'i{--ddk-filenames:DDK%s}\n' "$payload" > "$tmp"
mv -f "$tmp" INDEX.css
echo "Indexed $count additions. Reopen OPEN-TOOLS.html or reload its tab."
