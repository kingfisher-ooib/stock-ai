#!/bin/zsh
set -eu

readonly REPOSITORY="/Users/yuki/dev/stock-pj"
readonly SOURCE="${REPOSITORY}/automation/macos/StockPJMarketspeedCapture.c"
readonly APP="${REPOSITORY}/automation/macos/StockPJMarketspeedCapture.app"
readonly EXECUTABLE="${APP}/Contents/MacOS/StockPJMarketspeedCapture"

/usr/bin/clang -std=c11 -Wall -Wextra -Werror -O2 -framework CoreGraphics \
  -o "${EXECUTABLE}" "${SOURCE}"
/usr/bin/codesign --force --deep --sign - "${APP}"
/usr/bin/codesign --verify --deep --strict --verbose=2 "${APP}"
