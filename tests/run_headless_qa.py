"""Run the isolated Chrome suites. Start tests/run_browser_qa.py first.
Requires Playwright in the development environment and installed Google Chrome.
"""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get('QA_OUT_DIR', ROOT / 'docs'))
report = []
with sync_playwright() as p:
    browser = p.chromium.launch(channel='chrome', headless=True)
    page = browser.new_page(viewport={'width': 1440, 'height': 1000})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    for route in ['_qa', '_voice_qa']:
        page.goto(f"http://127.0.0.1:{os.environ.get('QA_PORT', '5002')}/" + route)
        page.wait_for_function("document.getElementById('status').textContent !== 'Running…'", timeout=240000)
        status = page.locator('#status').inner_text()
        checks = page.locator('#checks li').all_text_contents()
        report.append({'suite': route, 'status': status, 'checks': checks})
        page.screenshot(path=str(OUT / f'final-polish-{route}.png'), full_page=True)
        print(route, status, len(checks), 'checks', flush=True)
        if 'FAILED' in status:
            print('\n'.join(checks[-4:]), flush=True)
    browser.close()
result = {'browser': 'headless installed Google Chrome', 'suites': report, 'page_errors': errors,
          'passed': all('FAILED' not in r['status'] for r in report) and not errors}
(OUT / 'final-polish-browser-check.json').write_text(json.dumps(result, indent=2) + '\n')
raise SystemExit(0 if result['passed'] else 1)
