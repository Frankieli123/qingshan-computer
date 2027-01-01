#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
mkdir -p build dist
python3 payload.py
convert Mark.png -define icon:auto-resize=128,64,48,32,24,16 build/Qingshan.ico
MCS=(mcs -langversion:6 -sdk:4.7.2 -platform:anycpu -optimize+ -r:System.Windows.Forms -r:System.Drawing -r:System.Web.Extensions -r:System.Security -r:System.IO.Compression -r:System.Xml.Linq -resource:Mark.png,Mark.png)
"${MCS[@]}" -target:winexe -out:build/Qingshan.exe -win32icon:build/Qingshan.ico src/*.cs
"${MCS[@]}" -target:exe -out:build/Test.exe -main:Qingshan.Suite src/*.cs test/*.cs
mono build/Test.exe
for suite in link-tests ui; do
  if command -v qs-xvfb >/dev/null; then qs-xvfb mono build/Test.exe "$suite"
  elif command -v xvfb-run >/dev/null; then xvfb-run -a mono build/Test.exe "$suite"; fi
done
if [[ "${1:-}" = '--test-only' ]]; then exit 0; fi
python3 -c 'from pathlib import Path; Path("build/Guide.txt").write_bytes(Path("Guide.txt").read_text().replace("\n","\r\n").encode("utf-8-sig"))'
makensis -V2 installer.nsi
