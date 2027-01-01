#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
test "$(uname -s)" = Darwin
version=5.1.0
name="晴山客户端预览版.app"
target="dist/Qingshan-Mac-$version.pkg"
mkdir -p dist
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
app="$work/root/Applications/$name/Contents"
mkdir -p "$app/MacOS" "$app/Resources"
for arch in arm64 x86_64; do
  xcrun swiftc -swift-version 5 -parse-as-library -target "$arch-apple-macosx13.0" -O Qingshan.swift Preferences.swift Updates.swift -o "$work/ui-$arch"
done
xcrun lipo -create "$work/ui-arm64" "$work/ui-x86_64" -output "$app/MacOS/Qingshan"
xcrun lipo "$app/MacOS/Qingshan" -verify_arch arm64 x86_64
xcrun swiftc -swift-version 5 -parse-as-library Preferences.swift Updates.swift ../tests/UpdateTests.swift -o "$work/check"
"$work/check"
if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
  xcrun swiftc -swift-version 5 -parse-as-library -D QS_WINDOW_TEST Qingshan.swift Preferences.swift Updates.swift ../tests/MacWindowTests.swift -o "$work/window-check"
  /usr/bin/python3 -c 'import subprocess,sys; subprocess.run([sys.argv[1]],timeout=45,check=True)' "$work/window-check"
fi
cp ./*.py ../core/qs_*.py "$app/Resources/"
chmod 644 "$app/Resources/"*.py
mkdir "$work/AppIcon.iconset"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" ../windows/Mark.png --out "$work/AppIcon.iconset/icon_$size"x"$size.png" >/dev/null
  sips -z "$((size*2))" "$((size*2))" ../windows/Mark.png --out "$work/AppIcon.iconset/icon_$size"x"$size@2x.png" >/dev/null
done
iconutil -c icns "$work/AppIcon.iconset" -o "$app/Resources/AppIcon.icns"
cp Info.plist "$app/"
plutil -lint "$app/Info.plist"
for key in CFBundleName CFBundleDisplayName; do
  test "$(/usr/libexec/PlistBuddy -c "Print :$key" "$app/Info.plist")" = "${name%.app}"
done
test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Info.plist")" = "$version"
codesign -s - --force --timestamp=none "$work/root/Applications/$name"
codesign --verify --strict --verbose=2 "$work/root/Applications/$name"
pkgbuild --analyze --root "$work/root" "$work/parts.plist"
/usr/libexec/PlistBuddy -c 'Set :0:BundleIsRelocatable false' -c 'Set :0:BundleOverwriteAction upgrade' "$work/parts.plist"
pkgbuild --root "$work/root" --component-plist "$work/parts.plist" --identifier cc.slee.qingshan.client.preview5.pkg \
  --version "$version" --install-location / --ownership recommended "$work/Qingshan.pkg"
productbuild --distribution Distribution.xml --package-path "$work" "$target"
pkgutil --expand-full "$target" "$work/expanded"
test -f "$work/expanded/Qingshan.pkg/Payload/Applications/$name/Contents/Resources/supervisor.py"
codesign --verify --strict "$work/expanded/Qingshan.pkg/Payload/Applications/$name"
for file in ./*.py ../core/qs_*.py; do cmp "$file" "$work/expanded/Qingshan.pkg/Payload/Applications/$name/Contents/Resources/$(basename "$file")"; done
"$work/check" "$target"
shasum -a 256 "$target"
