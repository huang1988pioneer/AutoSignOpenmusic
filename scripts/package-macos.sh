#!/bin/bash
# Build a Finder application. The script is only for packaging.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${2:-$(uname -m)}" in
  arm64|osx-arm64) rid=osx-arm64; arch=arm64 ;;
  x86_64|osx-x64) rid=osx-x64; arch=x86_64 ;;
  *) echo "Unsupported macOS architecture" >&2; exit 1 ;;
esac
version="${3:-$(plutil -extract CFBundleShortVersionString raw OpenMusicFlow/Info.plist)}"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Invalid version" >&2; exit 1; }
destination="${1:-$PWD/artifacts}"
app="$destination/OpenMusic Flow.app"
if [[ -e "$app" || -L "$app" ]]; then
  echo "Choose an empty build destination. $app already exists." >&2
  exit 1
fi
mkdir -p "$destination"
destination="$(cd "$destination" && pwd)"
app="$destination/OpenMusic Flow.app"
stage="$(mktemp -d "$destination/.openmusic-build.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
bundle="$stage/OpenMusic Flow.app"
contents="$bundle/Contents"
mkdir -p "$contents/Resources"
dotnet publish OpenMusicFlow/OpenMusicFlow.csproj -c Release -r "$rid" --self-contained true \
  -p:Version="$version" -p:DebugType=None -p:DebugSymbols=false -o "$contents/MacOS" --nologo
cp OpenMusicFlow/Info.plist "$contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$version" "$contents/Info.plist"
plutil -replace CFBundleVersion -string "$version" "$contents/Info.plist"
cp OpenMusicFlow/Assets/OpenMusicFlow.icns "$contents/Resources/"
# Keep Playwright's data out of the executable directory for codesign.
mv "$contents/MacOS/.playwright" "$contents/Resources/playwright"
ln -s ../Resources/playwright "$contents/MacOS/.playwright"
test -x "$contents/MacOS/OpenMusicFlow"
test -x "$contents/MacOS/.playwright/node/darwin-${rid#osx-}/node"
test -s "$contents/MacOS/.playwright/package/cli.js"
for binary in OpenMusicFlow libcoreclr.dylib libAvaloniaNative.dylib; do
  lipo "$contents/MacOS/$binary" -verify_arch "$arch"
done
plutil -lint "$contents/Info.plist"
codesign --force --deep --sign - --timestamp=none "$bundle"
codesign --verify --deep --strict "$bundle"
mv "$bundle" "$app"
printf '%s\n' "$app"
