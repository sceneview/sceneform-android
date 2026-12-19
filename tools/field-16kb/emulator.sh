#!/bin/bash
# Boots a 16 KB page-size emulator and starts the app before and after the advice.
# usage: emulator.sh <out dir>   (reads report.json written by field.py)
OUT="$1"; API="${FIELD_API:-35}"
export ANDROID_HOME="${ANDROID_HOME:-/usr/local/lib/android/sdk}"
# avdmanager follows XDG_CONFIG_HOME on the hosted image, the emulator does not.
export ANDROID_AVD_HOME="$HOME/.android/avd"; mkdir -p "$ANDROID_AVD_HOME"
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/emulator:$ANDROID_HOME/platform-tools:$PATH"
BT="$ANDROID_HOME/build-tools/$(ls "$ANDROID_HOME/build-tools" | sort -V | tail -1)"
# The published version when the advice built, the candidate otherwise.
read -r BEFORE AFTER < <(python3 -I -c 'import json,sys; r=json.load(open(sys.argv[1])); print(r.get("apk_before") or "-", r.get("apk_after") or r.get("apk_candidate") or "-")' "$OUT/report.json")
[ "$AFTER" = "-" ] && [ "$BEFORE" = "-" ] && { echo "no APK to start"; exit 0; }
sudo chmod 666 /dev/kvm
IMG="system-images;android-$API;google_apis_ps16k;x86_64"
{ yes | sdkmanager --install emulator platform-tools "$IMG"; echo no | avdmanager create avd -f -n ps16k -k "$IMG" -d pixel_6; } > "$OUT/sdk.log" 2>&1
[ -f "$ANDROID_AVD_HOME/ps16k.ini" ] || { echo "no AVD: $(tail -c 300 "$OUT/sdk.log")"; exit 0; }
(cd "$ANDROID_HOME/emulator" && nohup ./emulator -avd ps16k -no-window -gpu swiftshader_indirect -camera-back virtualscene -camera-front emulated -no-snapshot -noaudio -no-boot-anim -memory 4096 > "$OUT/emulator.log" 2>&1 &)
timeout 420 adb wait-for-device shell 'while [ "$(getprop sys.boot_completed)" != 1 ]; do sleep 2; done' || { echo "emulator did not boot"; exit 0; }
adb root > /dev/null 2>&1; sleep 4; adb wait-for-device
echo "emulator: api=$(adb shell getprop ro.build.version.sdk | tr -d '\r') page_size=$(adb shell getconf PAGE_SIZE | tr -d '\r')"
curl -fsSL --retry 3 -o /tmp/arcore.apk https://github.com/google-ar/arcore-android-sdk/releases/download/1.58.0/Google_Play_Services_for_AR_1.58.0_x86_for_emulator.apk && adb install -r -g /tmp/arcore.apk > "$OUT/arcore-install.txt" 2>&1
adb shell settings put global window_animation_scale 0; adb shell input keyevent 82
try() { # label apk
  local L="$1" A="$2" P ACT n=0
  [ "$A" = "-" ] && { echo "$L: no APK"; return; }
  P=$("$BT/aapt2" dump badging "$A" | sed -n "s/^package: name='\([^']*\)'.*/\1/p")
  if ! adb install -r -g "$A" > "$OUT/$L.install.txt" 2>&1; then
    echo "$L: install refused ($(grep -o 'INSTALL_[A-Z_]*' "$OUT/$L.install.txt" | head -1))"; return; fi
  "$BT/aapt2" dump xmltree --file AndroidManifest.xml "$A" > "$OUT/$L.manifest.txt"
  python3 -I - "$OUT/$L.manifest.txt" "$P" > "$OUT/$L.activities.txt" <<'PY'
import re,sys
t=open(sys.argv[1],errors="replace").read().splitlines(); cur=None
for l in t:
    m=re.search(r"E: ([\w\-]+)",l)
    if m: cur=m.group(1)
    if cur=="activity":
        n=re.search(r'android:name\(0x[0-9a-f]+\)="([^"]+)"',l)
        if n and not re.search(r"^(com\.google\.android|androidx\.|com\.google\.ar|com\.google\.firebase|com\.facebook)",n.group(1)): print(n.group(1)); cur=None
PY
  # Launcher first, then every other activity of the app: most AR screens sit behind a menu or a login.
  { echo LAUNCHER; head -6 "$OUT/$L.activities.txt"; } | while read -r ACT; do
    n=$((n+1)); adb logcat -c < /dev/null; adb shell am force-stop "$P" < /dev/null
    if [ "$ACT" = LAUNCHER ]; then adb shell monkey -p "$P" -c android.intent.category.LAUNCHER 1 < /dev/null > /dev/null 2>&1
    else adb shell am start -n "$P/$ACT" < /dev/null > "$OUT/$L.$n.start.txt" 2>&1; fi
    sleep 9
    adb logcat -d < /dev/null > "$OUT/$L.$n.logcat.txt" 2>/dev/null
    adb exec-out screencap -p < /dev/null > "$OUT/$L.$n.png" 2>/dev/null
    local pid; pid=$(adb shell pidof "$P" < /dev/null | tr -d '\r')
    local maps=""; [ -n "$pid" ] && maps=$(adb shell "cat /proc/${pid%% *}/maps" < /dev/null | grep -oE 'lib(filament|gltfio|filament-utils|arcore_sdk|sceneform|filamat|arsceneview|rendertoolkit)[a-z_\-]*\.so' | sort -u | tr '\n' ' ')
    local crash; crash=$(grep -cE 'FATAL EXCEPTION|Fatal signal|beginning of crash' "$OUT/$L.$n.logcat.txt")
    echo "$ACT|alive=${pid:+yes}|crash=$crash|native=$maps" >> "$OUT/$L.summary.txt"
    echo "$L activity#$n alive=${pid:-no} crash=$crash native=[$maps] dlopen_errors=$(grep -cE 'dlopen failed|program alignment|UnsatisfiedLinkError' "$OUT/$L.$n.logcat.txt") ar_fragment=$(grep -cE 'ArSceneView|Sceneform|Filament' "$OUT/$L.$n.logcat.txt")"
  done
  adb uninstall "$P" > /dev/null 2>&1
}
try before "$BEFORE"
try after "$AFTER"
LEGACY=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("apk_legacy") or "-")' "$OUT/report.json")
[ "$LEGACY" = "-" ] || try legacy "$LEGACY"
adb emu kill > /dev/null 2>&1; exit 0
