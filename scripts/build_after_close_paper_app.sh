#!/bin/zsh
set -eu

readonly REPOSITORY="/Users/yuki/dev/stock-pj"
readonly SOURCE="${REPOSITORY}/automation/macos/StockPJAfterClosePaper/App.swift"
readonly APP="${REPOSITORY}/automation/macos/StockPJAfterClosePaper.app"
readonly EXECUTABLE="${APP}/Contents/MacOS/StockPJAfterClosePaper"

/bin/mkdir -p "${APP}/Contents/MacOS"
/usr/bin/xcrun swiftc -O -target arm64-apple-macos13.0 -framework AppKit -framework WebKit \
  -o "${EXECUTABLE}" "${SOURCE}"
/usr/bin/codesign --force --deep --sign - "${APP}"
/usr/bin/codesign --verify --deep --strict --verbose=2 "${APP}"
