#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
version="${1:?Pass a release version}"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 1
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
app="$stage/OpenMusicFlow"
out="$PWD/dist/OpenMusicFlow-linux-x64"
mkdir -p dist
dotnet publish OpenMusicFlow/OpenMusicFlow.csproj -c Release -r linux-x64 --self-contained true \
  -p:Version="$version" -p:DebugType=None -p:DebugSymbols=false -o "$app" --nologo
test -x "$app/OpenMusicFlow"
test -x "$app/.playwright/node/linux-x64/node"
test -s "$app/.playwright/package/cli.js"
test -s "$app/libcoreclr.so"
cp OpenMusicFlow/Assets/OpenMusicFlow.png "$app/"
tar -czf "$out.tar.gz" -C "$stage" OpenMusicFlow
mkdir -p "$stage/extracted"
tar -xzf "$out.tar.gz" -C "$stage/extracted"
test -x "$stage/extracted/OpenMusicFlow/OpenMusicFlow"
test -x "$stage/extracted/OpenMusicFlow/.playwright/node/linux-x64/node"

root="$stage/debian"
mkdir -p "$root/DEBIAN" "$root/opt" "$root/usr/share/applications"
mv "$app" "$root/opt/OpenMusicFlow"
install -Dm644 OpenMusicFlow/Assets/OpenMusicFlow.png "$root/usr/share/icons/hicolor/256x256/apps/openmusic-flow.png"
cat > "$root/usr/share/applications/openmusic-flow.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=OpenMusic Flow
Exec=/opt/OpenMusicFlow/OpenMusicFlow
Icon=openmusic-flow
Categories=Utility;
Terminal=false
DESKTOP
cat > "$root/DEBIAN/control" <<EOF
Package: openmusic-flow
Version: $version
Architecture: amd64
Maintainer: AutoSignOpenmusic <huang1988pioneer@users.noreply.github.com>
Homepage: https://github.com/huang1988pioneer/AutoSignOpenmusic
Depends: libc6, libgcc-s1, libstdc++6, libfontconfig1, libx11-6, libice6, libsm6, libxext6, libxrandr2, libxi6, libxcursor1, libxrender1, libxfixes3, zlib1g
Recommends: gh
Description: OpenMusic Flow desktop dashboard for GitHub Actions
EOF
dpkg-deb --root-owner-group -Zgzip --build "$root" "$out.deb"
test "$(dpkg-deb -f "$out.deb" Version)" = "$version"
dpkg-deb -x "$out.deb" "$stage/installed"
test -x "$stage/installed/opt/OpenMusicFlow/OpenMusicFlow"
