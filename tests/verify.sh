#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
for t in tests/test_{app_ops,diagnostics,purge_ops,cross_volume,roundtrip,settings,sources}.py; do
  python3 -IB "$t"
done
python3 -IB tests/test_center.py
python3 -IB macos/tests/test_home_link.py
bash windows/build.sh
python3 -IB windows/verify.py
python3 -IB tests/test_both.py
python3 -IB tests/test_projects.py
python3 -IB tests/test_link.py
python3 -IB tests/test_office.py
