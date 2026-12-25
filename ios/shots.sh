#!/bin/bash
# Installs the simulator build on an iPhone (and an iPhone Duo, when this Xcode has one) and saves screenshots.
set -u
APP=$(find build/sim -name 'UAENumbers.app' -type d | head -1)
mkdir -p shots
xcrun simctl list devices available -j > devices.json
pick() { python3 - "$1" <<'P'
import json,sys
want=sys.argv[1]
devs=[d for rt,ds in json.load(open('devices.json'))['devices'].items() if 'iOS' in rt for d in ds]
m=[d for d in devs if want in d['name']]
print(m[-1]['udid'] if m else '')
P
}
echo "Available iPhones:"; python3 -c "import json;[print(' ',d['name']) for rt,ds in json.load(open('devices.json'))['devices'].items() if 'iOS' in rt for d in ds if 'iPhone' in d['name']]"
for want in "iPhone 17 Pro" "Duo"; do
  id=$(pick "$want"); [ -z "$id" ] && id=$([ "$want" = "Duo" ] || pick "iPhone")
  if [ -z "$id" ]; then echo "No simulator for $want"; continue; fi
  name=$(echo "$want" | tr ' ' '-')
  xcrun simctl boot "$id" || true
  xcrun simctl bootstatus "$id" -b
  xcrun simctl status_bar "$id" override --time 9:41 --batteryState charged --batteryLevel 100 --cellularBars 4 || true
  xcrun simctl install "$id" "$APP"
  for combo in "ar light plates 380" "ar dark plates 380" "ar light num 320" "ar light top 0"; do
    set -- $combo
    xcrun simctl terminate "$id" com.dunestudio.uaenumbers 2>/dev/null || true
    xcrun simctl launch "$id" com.dunestudio.uaenumbers -previewLang "$1" -previewTheme "$2" -previewSection "$3" -previewScroll "$4"
    sleep 15
    xcrun simctl io "$id" screenshot "shots/$name-$1-$2-$3.png"
  done
  xcrun simctl terminate "$id" com.dunestudio.uaenumbers 2>/dev/null || true
  xcrun simctl launch "$id" com.dunestudio.uaenumbers -previewLang ar -previewTheme light -previewSignIn YES
  sleep 15
  xcrun simctl io "$id" screenshot "shots/$name-ar-light-signin.png"
  xcrun simctl shutdown "$id" || true
done
ls -la shots
