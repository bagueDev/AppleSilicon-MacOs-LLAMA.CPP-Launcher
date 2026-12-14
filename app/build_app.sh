#!/bin/sh
# Baut "bagueDev Launcher.app" und eine .dmg nach dist/.
# Braucht auf dem Bau-Rechner: Apple Silicon und die Command Line Tools (swiftc).
# Wer die App benutzt, braucht nichts davon.
set -eu
cd "$(dirname "$0")/.."
ROOT=$(pwd)
DIST="$ROOT/dist"
CACHE="$DIST/cache"
APP="$DIST/bagueDev Launcher.app"
RES="$APP/Contents/Resources"

# Eingebaute Versionen – zum Aktualisieren Tag UND Prüfsumme ändern
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261211/cpython-3.13.18%2B20261211-aarch64-apple-darwin-install_only_stripped.tar.gz"
PY_SHA="20f92cc152f5aa46ea47acace237833feb7c1b2a538e7845cca186aa69f99041"
LLAMA_TAG="b13043"
LLAMA_SHA="59f83eb1d6ca44da1df84a7d7cd4f36f7cb42a3769ac3bdc5dc737be133303d8"

fetch() {  # URL Prüfsumme Zieldatei
    [ -f "$3" ] || curl -fL --progress-bar -o "$3" "$1"
    if [ "$(shasum -a 256 "$3" | cut -d' ' -f1)" != "$2" ]; then
        rm -f "$3"
        echo "Fehler: Prüfsumme von $(basename "$3") stimmt nicht – Datei gelöscht." >&2
        exit 1
    fi
}

VERSION=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' bagueDEV_Launcher.py)
SHORT=${VERSION%-arm}
mkdir -p "$CACHE"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$RES/launcher" "$RES/llama"

echo "== Python und llama.cpp $LLAMA_TAG laden und prüfen"
fetch "$PY_URL" "$PY_SHA" "$CACHE/python.tar.gz"
fetch "https://github.com/ggml-org/llama.cpp/releases/download/$LLAMA_TAG/llama-$LLAMA_TAG-bin-macos-arm64.tar.gz" \
      "$LLAMA_SHA" "$CACHE/llama-$LLAMA_TAG.tar.gz"
tar -xzf "$CACHE/python.tar.gz" -C "$RES"
tar -xzf "$CACHE/llama-$LLAMA_TAG.tar.gz" -C "$RES/llama" --strip-components 1
# für den Launcher unnötige Teile von Python
for d in "$RES"/python/lib/python3.*/test "$RES"/python/lib/python3.*/idlelib "$RES"/python/lib/python3.*/tkinter \
         "$RES"/python/lib/python3.*/turtledemo "$RES"/python/lib/python3.*/ensurepip \
         "$RES"/python/lib/tcl* "$RES"/python/lib/tk* "$RES"/python/include "$RES"/python/share; do
    rm -rf "$d"
done

echo "== Launcher $VERSION kopieren"
cp bagueDEV_Launcher.py gemma_fixed.jinja gptoss_fixed.jinja qwen_fixed.jinja setup_sensors.sh LICENSE "$RES/launcher/"

echo "== Icon"
ICONSET="$CACHE/AppIcon.iconset"
rm -rf "$ICONSET" && mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
    sips -z $s $s app/icon-1024.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
    sips -z $((s * 2)) $((s * 2)) app/icon-1024.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$RES/AppIcon.icns"

echo "== Fenster übersetzen"
xcrun swiftc -O -target arm64-apple-macos12.0 app/main.swift -o "$APP/Contents/MacOS/bagueDevLauncher"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>bagueDev Launcher</string>
  <key>CFBundleIdentifier</key><string>dev.bague.launcher</string>
  <key>CFBundleExecutable</key><string>bagueDevLauncher</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundleShortVersionString</key><string>$SHORT</string>
  <key>CFBundleVersion</key><string>$SHORT</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>NSLocalNetworkUsageDescription</key><string>llama-server und der RPC-Helfer sind für andere Rechner im Heimnetz erreichbar.</string>
  <key>NSRemovableVolumesUsageDescription</key><string>Modelle von externen Laufwerken laden.</string>
  <key>NSDocumentsFolderUsageDescription</key><string>Modelle aus dem Ordner Dokumente laden.</string>
  <key>NSDownloadsFolderUsageDescription</key><string>Modelle aus dem Ordner Downloads laden.</string>
</dict></plist>
PLIST

echo "== Signieren (ad hoc, ohne Apple-Entwicklerkonto)"
xattr -cr "$APP"
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

echo "== DMG"
STAGE="$CACHE/dmg"
rm -rf "$STAGE" && mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
DMG="$DIST/bagueDev-Launcher-$VERSION.dmg"
hdiutil create -quiet -volname "bagueDev Launcher" -srcfolder "$STAGE" -format UDZO -ov "$DMG"
rm -rf "$STAGE"
echo "Fertig: $APP"
echo "        $DMG"
