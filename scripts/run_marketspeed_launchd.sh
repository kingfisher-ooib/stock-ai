#!/bin/zsh
set -eu

readonly APP="/Users/yuki/Applications/StockPJMarketspeedCapture.app"
readonly STATUS="/Users/yuki/dev/stock-pj/data/automation/marketspeed-forward.last-exit"
readonly MODE="${1:-scheduled}"

if [[ "${MODE}" != "scheduled" && "${MODE}" != "probe" \
    && "${MODE}" != "request-screen-permission" ]]; then
  exit 64
fi

readonly TOKEN="run-$(/bin/date +%s)-$$"
/usr/bin/open -W -n "${APP}" --args "${MODE}" "--run-token=${TOKEN}"
open_status=$?
if [[ ${open_status} -ne 0 ]]; then
  exit ${open_status}
fi
if [[ ! -s "${STATUS}" ]]; then
  exit 75
fi

IFS=' ' read -r observed_token app_status < "${STATUS}"
if [[ "${observed_token}" != "${TOKEN}" || ! "${app_status}" =~ ^[0-9]+$ ]]; then
  exit 75
fi
exit ${app_status}
