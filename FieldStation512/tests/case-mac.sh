#!/bin/bash
set -eu
# shellcheck disable=SC1091
source "$(dirname "$0")/../incident/Start-Mac.command"
folder=$1/DDK-fixture-mac
mkdir -m 700 "$folder"
days=7
n=0
# Synthetic platform commands. The date and stat shims run under Linux.
date(){ if [[ $1 == -u && ${2:-} == -r ]];then /bin/date -u -d "@$3" "$4";else /bin/date "$@";fi; }
stat(){ /bin/date +%s; }
ps(){ printf '/Example/ScreenConnect Client.app/Contents/bin\n'; }
pkgutil(){ printf 'sample.package\n'; }
control(){ row Control "$1" 'Fixture' test; }
mkdir "$folder/test"
inventory_source=$(declare -f inventory)
eval "${inventory_source/inventory/fixture_inventory}"
inventory(){ if [[ $1 == /Applications ]];then fixture_inventory "$folder/test" Applications '*.app';fi; }
history(){ row Install 'Test update' 'Installation record' InstallHistory; }
mkdir "$folder/test/AnyDesk.app"
journal Fixture Started
sweep
grep -q 'AnyDesk' "$folder/Scan-001.tsv"
grep -q 'ScreenConnect' "$folder/Scan-001.tsv"
manual 'Remote software cleanup' <<< d
mv "$folder/test/AnyDesk.app" "$folder/test/Example.app"
sweep
! grep -q 'AnyDesk' "$folder/Scan-002.tsv"
grep -q 'Reported complete' "$folder/Actions.tsv"
printf 'PASS synthetic Mac changes, remote process, action log and rescan\n'
