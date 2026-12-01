#!/usr/bin/env bash
# Checks for the i18n work: compile, tests, JS syntax, markers. Prints ALL OK when everything passes.
cd "$(dirname "$0")/player" || exit 1
fail=0; T=$(mktemp -d)
for f in *.py ../player-app; do ../venv/bin/python -m py_compile "$f" 2>"$T/e" || { echo "COMPILE FAIL $f"; head -5 "$T/e"; fail=1; }; done
../venv/bin/python -m pytest -q test_libtools.py >"$T/libtools" 2>&1 || { cat "$T/libtools"; fail=1; }
AF_TEST_REAL=1 timeout 300 ../analyzer-venv/bin/python -m pytest -q -x test_analysis.py >"$T/p" 2>&1 || { echo "test_analysis FAIL"; tail -15 "$T/p"; fail=1; }
for js in i18n m3u player-controls; do
  node --check "web/$js.js" || fail=1
done
for h in index remote listen; do
  python3 -c "import re,sys;s=open('web/$h.html').read();print('\n'.join(re.findall(r'<script>(.*?)</script>',s,re.S)))" >"$T/$h.js"
  node --check "$T/$h.js" 2>"$T/e" || { echo "JS SYNTAX FAIL web/$h.html (line numbers are of the extracted script)"; head -8 "$T/e"; fail=1; }
done
node -e "require('vm').runInNewContext(require('fs').readFileSync('web/i18n.js','utf8'),{window:{}})" || { echo "i18n.js does not evaluate"; fail=1; }
python3 -c "import sys;sys.path.insert(0,'.');import i18n_es;assert isinstance(i18n_es.ES,dict)" || { echo "i18n_es.py broken"; fail=1; }
rm -rf "$T"; [ $fail = 0 ] && echo "ALL OK"; exit $fail
