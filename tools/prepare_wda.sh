#!/bin/bash
# Make the Appium-bundled WebDriverAgent project buildable by the installed Xcode.
set -euo pipefail

MIN_TARGET="${1:-15.0}"
PROJECT="$HOME/.appium/node_modules/appium-xcuitest-driver/node_modules/appium-webdriveragent/WebDriverAgent.xcodeproj/project.pbxproj"

if [ ! -f "$PROJECT" ]; then
    echo "[x] WDA project not found at $PROJECT"
    echo "    Is the xcuitest driver installed?  appium driver list --installed"
    exit 1
fi

CURRENT=$(grep -o 'IPHONEOS_DEPLOYMENT_TARGET = [0-9.]*;' "$PROJECT" | sort -u)
echo "[*] current: $CURRENT"

if ! grep -q 'IPHONEOS_DEPLOYMENT_TARGET = 1[34]\.0;' "$PROJECT"; then
    echo "[ok] nothing below $MIN_TARGET — no change needed"
    exit 0
fi

[ -f "$PROJECT.ibyte-backup" ] || cp "$PROJECT" "$PROJECT.ibyte-backup"
sed -i '' "s/IPHONEOS_DEPLOYMENT_TARGET = 1[34]\.0;/IPHONEOS_DEPLOYMENT_TARGET = $MIN_TARGET;/g" "$PROJECT"
echo "[ok] raised to $MIN_TARGET  (backup: $PROJECT.ibyte-backup)"
