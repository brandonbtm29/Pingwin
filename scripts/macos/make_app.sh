#!/bin/bash
# Makes "Pingwin Dashboard.app", which opens the dashboard and starts Pingwin first if needed.
# Goes in ~/Applications unless you name another folder.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" || exit 1
app="${1:-$HOME/Applications}/Pingwin Dashboard.app"
id="io.github.brandonbtm29.pingwin-dashboard"
if [ -e "$app" ] && [ "$(plutil -extract CFBundleIdentifier raw "$app/Contents/Info.plist" 2>/dev/null)" != "$id" ]; then
    echo "There's already something else at $app, so it was left alone."
    exit 1
fi
set -e
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
icons="$(mktemp -d)/pingwin.iconset"
mkdir "$icons"
for size in 16 32 128 256 512; do
    sips -z $size $size "$root/assets/pingwin-icon-1024.png" --out "$icons/icon_${size}x${size}.png" >/dev/null
    sips -z $((size * 2)) $((size * 2)) "$root/assets/pingwin-icon-1024.png" --out "$icons/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$icons" -o "$app/Contents/Resources/pingwin.icns"
rm -r "$(dirname "$icons")"
printf '#!/bin/bash\nexec /bin/bash %q\n' "$root/scripts/macos/open_dashboard.sh" >"$app/Contents/MacOS/pingwin-dashboard"
chmod +x "$app/Contents/MacOS/pingwin-dashboard"
info="$app/Contents/Info.plist"
rm -f "$info"
plutil -create xml1 "$info"
plutil -insert CFBundleIdentifier -string "$id" "$info"
plutil -insert CFBundleName -string "Pingwin Dashboard" "$info"
plutil -insert CFBundleDisplayName -string "Pingwin Dashboard" "$info"
plutil -insert CFBundleExecutable -string pingwin-dashboard "$info"
plutil -insert CFBundleIconFile -string pingwin "$info"
plutil -insert CFBundlePackageType -string APPL "$info"
plutil -insert CFBundleShortVersionString -string 1.0 "$info"
plutil -insert LSUIElement -bool true "$info"
codesign --force --sign - "$app" 2>/dev/null
echo "Made $app"
