#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mode="${1:-release}"
opts=(-O)
src=(Sources/*.swift)
out=build
case "$mode" in
  qa) out=.build/qa; opts=(-D QA -Onone); src+=(Tests/UIHarness.swift Tests/Showcase.swift) ;;
  release|install) ;;
  *) echo 'usage: ./build.sh [qa|release|install]' >&2; exit 2 ;;
esac
app="$out/Leo.app"
res="$app/Contents/Resources"
exe="$app/Contents/MacOS"
mkdir -p "$res/Backend" "$exe" .build/Leo.iconset
chmod 700 .build
cp Resources/Info.plist "$app/Contents/Info.plist"
if [[ "$mode" == qa ]]; then
  plutil -replace CFBundleIdentifier -string com.avifenesh.leo.qa "$app/Contents/Info.plist"
fi
cp Resources/Leo.png "$res/"
cp Backend/*.py "$res/Backend/"
if [[ ! -f .build/Leo.icns || .build/Leo.icns -ot Resources/Leo.png || .build/Leo.icns -ot Tests/BuildIcon.swift ]]; then
  xcrun swift Tests/BuildIcon.swift Resources/Leo.png .build/Leo.iconset
  iconutil --convert icns --output .build/Leo.icns .build/Leo.iconset
fi
cp .build/Leo.icns "$res/"
xcrun clang -mmacosx-version-min=14.0 -O2 -Wall -Wextra -framework IOKit -framework CoreFoundation Sources/Sensors.c -o "$exe/leo-sensors"
xcrun swiftc -parse-as-library -target arm64-apple-macos14 "${opts[@]}" "${src[@]}" -o "$exe/Leo"
plutil -lint "$app/Contents/Info.plist"
codesign --force -s - "$exe/leo-sensors"
cp "$exe/leo-sensors" .build/leo-sensors
codesign --force -s - "$app"
codesign --verify --deep --strict "$app"
if [[ "$mode" == install ]]; then
  dest="$HOME/Applications/Leo.app"
  if [[ -e "$dest" ]] && [[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$dest/Contents/Info.plist" 2>/dev/null || true)" != com.avifenesh.leo ]]; then
    echo "There is another app named Leo at $dest. Leaving it untouched." >&2
    exit 1
  fi
  mkdir -p "$HOME/Applications"
  ditto "$app" "$dest"
  codesign --verify --deep --strict "$dest"
  echo "Installed $dest"
else
  echo "Built $app"
fi
