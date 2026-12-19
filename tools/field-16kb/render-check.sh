#!/bin/bash
# usage: render-check.sh <system image> <gpu mode> <out dir> <activity>=<apk> ...
set -u
IMG="$1"; GPU="$2"; mkdir -p "$3"; OUT="$(cd "$3" && pwd)"; shift 3
export ANDROID_HOME="${ANDROID_HOME:-/usr/local/lib/android/sdk}" ANDROID_AVD_HOME="$HOME/.android/avd"
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/emulator:$ANDROID_HOME/platform-tools:$PATH"
mkdir -p "$OUT" "$ANDROID_AVD_HOME"; sudo chmod 666 /dev/kvm
{ yes | sdkmanager --install emulator platform-tools "$IMG"; echo no | avdmanager create avd -f -n check -k "$IMG" -d pixel_6; } > "$OUT/sdk.log" 2>&1
[ -f "$ANDROID_AVD_HOME/check.ini" ] || { echo "no AVD"; tail -c 400 "$OUT/sdk.log"; exit 1; }
(cd "$ANDROID_HOME/emulator" && nohup ./emulator -avd check -no-window -gpu "$GPU" -camera-back virtualscene -camera-front emulated -no-snapshot -noaudio -no-boot-anim -memory 6144 > "$OUT/emulator.log" 2>&1 &)
timeout 480 adb wait-for-device shell 'while [ "$(getprop sys.boot_completed)" != 1 ]; do sleep 2; done' || { echo "emulator did not boot"; tail -20 "$OUT/emulator.log"; exit 1; }
echo "emulator api=$(adb shell getprop ro.build.version.sdk | tr -d '\r') page_size=$(adb shell getconf PAGE_SIZE | tr -d '\r')"
curl -fsSL --retry 3 -o /tmp/arcore.apk https://github.com/google-ar/arcore-android-sdk/releases/download/1.58.0/Google_Play_Services_for_AR_1.58.0_x86_for_emulator.apk && adb install -r -g /tmp/arcore.apk
for k in window_animation_scale transition_animation_scale animator_duration_scale; do adb shell settings put global $k 0; done
adb shell input keyevent 82
for pair in "$@"; do
  ACT="${pair%%=*}"; APK="${pair#*=}"; P="com.google.ar.sceneform.samples.fieldcheck.$(basename "$APK" .apk)"; L="$(basename "$APK" .apk)-$ACT"
  adb install -r -g "$APK" | tail -1; adb logcat -c
  adb shell am start -n "$P/com.google.ar.sceneform.samples.fieldcheck.$ACT"
  sleep 25; adb exec-out screencap -p > "$OUT/$L-1.png"; sleep 15; adb exec-out screencap -p > "$OUT/$L-2.png"
  adb logcat -d > "$OUT/$L.logcat.txt"
  PID=$(adb shell pidof "$P" | tr -d '\r')
  echo "=== $L alive=${PID:-no} fatal=$(grep -cE 'FATAL EXCEPTION|Fatal signal' "$OUT/$L.logcat.txt")"
  grep -E "FieldCheck|FATAL EXCEPTION|Fatal signal|AndroidRuntime|filament|Filament" "$OUT/$L.logcat.txt" | cut -c1-260 | tail -60
  adb shell am force-stop "$P"
done
adb emu kill > /dev/null 2>&1; exit 0
