#!/bin/bash
# Build a Finder application. The script is only for packaging.
set -euo pipefail
cd "$(dirname "$0")/.."
case "$(uname -m)" in
  arm64) rid=osx-arm64 ;;
  x86_64) rid=osx-x64 ;;
  *) echo "Unsupported architecture" >&2; exit 1 ;;
esac
destination="${1:-$PWD/artifacts}"
app="$destination/OpenMusic Flow.app"
if [[ -e "$app" || -L "$app" ]]; then
  echo "Choose an empty build destination. $app already exists." >&2
  exit 1
fi
mkdir -p "$destination"
stage="$(mktemp -d "$destination/.openmusic-build.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
bundle="$stage/OpenMusic Flow.app"
contents="$bundle/Contents"
mkdir -p "$contents/Resources"
dotnet publish OpenMusicFlow/OpenMusicFlow.csproj -c Release -r "$rid" --self-contained true \
  -p:DebugType=None -p:DebugSymbols=false -o "$contents/MacOS" --nologo
cp OpenMusicFlow/Info.plist "$contents/Info.plist"
cp OpenMusicFlow/Assets/OpenMusicFlow.icns "$contents/Resources/"
# Keep Playwright's data out of the executable directory for codesign.
mv "$contents/MacOS/.playwright" "$contents/Resources/playwright"
ln -s ../Resources/playwright "$contents/MacOS/.playwright"
plutil -lint "$contents/Info.plist"
codesign --force --deep --sign - --timestamp=none "$bundle"
codesign --verify --deep --strict "$bundle"
mv "$bundle" "$app"
printf '%s\n' "$app"
