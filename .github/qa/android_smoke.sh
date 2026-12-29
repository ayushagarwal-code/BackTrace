#!/usr/bin/env bash
# Run the exact signed release candidate on a stock API 34 emulator; verify upgrade and offline relaunch.
set -euo pipefail
APK="$1"; EXPECTED_PACKAGE="$2"; SIGN_REQUIRED="$3"; EXPECTED_VERSION="$4"
DIAGNOSTICS="$RUNNER_TEMP/jarvis-ui-diagnostics"
mkdir -p "$DIAGNOSTICS"
# OCR is a second actual-content check if native WebView accessibility lags.
if ! command -v tesseract >/dev/null; then
  sudo apt-get update -qq && sudo apt-get install -y tesseract-ocr
fi
AAPT="$(find "$ANDROID_HOME/build-tools" -name aapt | sort -V | tail -1)"
APKSIGNER="$(find "$ANDROID_HOME/build-tools" -name apksigner | sort -V | tail -1)"
[[ -x "$AAPT" && -x "$APKSIGNER" && -f "$APK" ]]
BADGING="$($AAPT dump badging "$APK")"
PACKAGE="$(sed -n "s/^package: name='\([^']*\)'.*/\1/p" <<< "$BADGING")"
VERSION="$(sed -n "s/^package: .*versionName='\([^']*\)'.*/\1/p" <<< "$BADGING")"
[[ "$PACKAGE" == "$EXPECTED_PACKAGE" && "$VERSION" == "$EXPECTED_VERSION" ]] || { echo "Package/version mismatch: $PACKAGE $VERSION"; exit 1; }
CERT="$($APKSIGNER verify --print-certs "$APK")"
if [[ "$SIGN_REQUIRED" == 'true' ]] && grep -qi 'CN=Android Debug' <<< "$CERT"; then
  echo 'Refusing debug-signed release candidate'; exit 1
fi
[[ -e /dev/kvm ]] || { echo 'Hardware KVM is unavailable'; exit 1; }
sudo chmod a+rw /dev/kvm
# sdkmanager may close stdin when finished; do not use a pipe that fails on SIGPIPE.
sdkmanager 'emulator' 'system-images;android-34;google_apis;x86_64'
# Pin all current and legacy SDK preference paths to one disposable directory.
export ANDROID_SDK_HOME="$RUNNER_TEMP/jarvis-android"
export ANDROID_USER_HOME="$ANDROID_SDK_HOME/.android"
export ANDROID_EMULATOR_HOME="$ANDROID_USER_HOME"
export ANDROID_AVD_HOME="$ANDROID_EMULATOR_HOME/avd"
mkdir -p "$ANDROID_AVD_HOME"
AVD_DIR="$ANDROID_AVD_HOME/jarvis-qa.avd"
printf 'no\n' | avdmanager create avd --force --name jarvis-qa --package 'system-images;android-34;google_apis;x86_64' --path "$AVD_DIR"
# Some avdmanager builds put the locator file under a different user-home path.
# Use the actual generated config to create its deterministic locator if absent.
test -s "$AVD_DIR/config.ini"
if [[ ! -s "$ANDROID_AVD_HOME/jarvis-qa.ini" ]]; then
  printf 'avd.ini.encoding=UTF-8\npath=%s\ntarget=android-34\n' "$AVD_DIR" > "$ANDROID_AVD_HOME/jarvis-qa.ini"
fi
EMULATOR="$ANDROID_HOME/emulator/emulator"
"$EMULATOR" -list-avds | grep -Fx jarvis-qa
"$EMULATOR" -avd jarvis-qa -no-window -no-audio -gpu swiftshader_indirect -no-boot-anim -no-snapshot -no-metrics > "$RUNNER_TEMP/emulator.log" 2>&1 &
EMULATOR_PID=$!
cleanup() { adb emu kill >/dev/null 2>&1 || true; kill "$EMULATOR_PID" 2>/dev/null || true; }
trap cleanup EXIT
for _ in $(seq 1 180); do
  if [[ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == '1' ]]; then break; fi
  kill -0 "$EMULATOR_PID" || { tail -100 "$RUNNER_TEMP/emulator.log"; exit 1; }
  sleep 2
done
[[ "$(adb shell getprop sys.boot_completed | tr -d '\r')" == '1' ]]
adb shell input keyevent 82
adb shell settings put global window_animation_scale 0
adb shell settings put global transition_animation_scale 0
adb shell settings put global animator_duration_scale 0
launch_count=0
launch() {
  launch_count=$((launch_count+1))
  local component
  component="$(adb shell cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER "$PACKAGE" | tr -d '\r' | tail -1)"
  [[ "$component" == "$PACKAGE/"* ]] || { echo "Missing launcher: $component"; return 1; }
  adb shell am start -W -n "$component" | tee "$RUNNER_TEMP/activity-start.txt"
  grep -q 'Status: ok' "$RUNNER_TEMP/activity-start.txt"
  sleep 6
  adb shell pidof "$PACKAGE" | grep -Eq '[0-9]'
  adb shell dumpsys activity activities | grep -E '(topResumedActivity|mResumedActivity)' | grep -F "$PACKAGE"
  # The UI can take longer than the launcher, especially after a clean install.
  # Capture both actual screen pixels and accessibility nodes before every check.
  # Keep a bounded retry window, and save evidence on failure.
  local visible=0 attempt=0 base deadline=$((SECONDS+45)) remaining
  while (( SECONDS < deadline )); do
    attempt=$((attempt+1))
    base="$DIAGNOSTICS/launch-${launch_count}-attempt-${attempt}"
    remaining=$((deadline-SECONDS))
    timeout "$remaining" adb exec-out screencap -p > "$base.png" || true
    remaining=$((deadline-SECONDS))
    (( remaining > 0 )) || break
    if timeout "$remaining" adb shell uiautomator dump /sdcard/jarvis-ui.xml >/dev/null; then
      remaining=$((deadline-SECONDS))
      (( remaining > 0 )) || break
      if timeout "$remaining" adb pull /sdcard/jarvis-ui.xml "$base.xml" >/dev/null; then
        remaining=$((deadline-SECONDS))
        (( remaining > 0 )) || break
        if timeout "$remaining" python3 .github/qa/verify_backtrace_ui.py "$base.xml" "$base.png" "$PACKAGE" > "$base.txt" 2>&1; then
          cat "$base.txt"
          visible=1
          break
        fi
        cat "$base.txt"
      fi
    fi
    remaining=$((deadline-SECONDS))
    (( remaining > 0 )) || break
    sleep "$((remaining < 4 ? remaining : 4))"
  done
  if [[ "$visible" != 1 ]]; then
    adb logcat -d -s chromium AndroidRuntime Capacitor > "$DIAGNOSTICS/webview.log" || true
    echo 'Visible BackTrace UI did not prove readiness within 45 seconds.'
    return 1
  fi
  # A process can stay alive after an Activity crash; check the crash buffer too.
  if adb logcat -b crash -d | grep -F "Process: $PACKAGE,"; then return 1; fi
}
adb logcat -b crash -c
adb install -g "$APK"
launch
adb shell svc wifi disable
adb shell svc data disable
adb shell am force-stop "$PACKAGE"
launch
echo 'Fresh install, launcher activity, and offline restart passed.'
if [[ "$SIGN_REQUIRED" == 'true' ]]; then
  # The fresh candidate is removed before installing the previously published APK.
  PREVIOUS="$RUNNER_TEMP/previous-apk"
  mkdir -p "$PREVIOUS"
  gh release download --repo "$GITHUB_REPOSITORY" --pattern '*-android.apk' --dir "$PREVIOUS"
  mapfile -t prior < <(find "$PREVIOUS" -name '*.apk' -type f)
  [[ "${#prior[@]}" == '1' ]] || { echo 'Expected exactly one prior signed APK'; exit 1; }
  adb uninstall "$PACKAGE"
  adb install -g "${prior[0]}"
  adb shell am force-stop "$PACKAGE"
  adb install -r -g "$APK"
  launch
  echo 'In-place installation over the latest released APK passed (signing and version ordering).'
fi
