#!/usr/bin/env python3
"""Browser acceptance against simulation ONLY; refuses a hardware backend.

Run when an authorized browser automation environment is available.
"""
import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import shutil
from urllib.request import build_opener, ProxyHandler
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, default=ROOT/'reports'/f'{datetime.now():%Y-%m-%d-%H%M%S}-visual-control-browser')
args = parser.parse_args()
BASE = 'http://127.0.0.1:8767'
urlopen = build_opener(ProxyHandler({})).open
assert json.load(urlopen(BASE + '/api/state'))['simulated'] is True
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, executable_path=shutil.which('google-chrome'))
    page = browser.new_page(viewport={'width':1440,'height':1100})
    errors, writes = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('request', lambda request: writes.append(request.url) if request.method=='POST' else None)
    page.goto(BASE)
    expect(page.locator('.joint-item')).to_have_count(14)
    page.wait_for_function('window.controlViewerDiagnostics?.modelReady', timeout=60000)
    assert not page.evaluate('window.controlViewerDiagnostics.meshErrors')
    assert not writes
    assert page.locator('#claim').is_disabled()
    page.locator('#preview-slider').fill('0.25')
    assert not writes
    assert page.locator('#apply-target').is_disabled()
    assert page.evaluate('window.controlViewerDiagnostics.previewTarget') is not None
    page.locator('#onsite').check()
    page.locator('#claim').click()
    expect(page.locator('#ownership')).to_have_text('本页已接管')
    page.locator('#enable').click()
    expect(page.locator('#apply-target')).to_be_enabled()
    before=json.load(urlopen(BASE+'/api/state'))['joints']['arm_right_R6_Joint']['position']
    page.locator('#apply-target').click()
    page.wait_for_function("document.getElementById('status').textContent.includes('保持')")
    state=json.load(urlopen(BASE+'/api/state'))
    delta=math.degrees(state['joints']['arm_right_R6_Joint']['position']-before)
    assert abs(delta-.25)<.001,delta
    # A second joint can be enabled while the first keeps holding.
    page.locator('#joint').select_option('arm_right_R7_Joint')
    expect(page.locator('#enable')).to_be_enabled()
    page.locator('#enable').click()
    expect(page.locator('#enabled-joints button')).to_have_count(2)
    page.locator('#target').fill('3')
    expect(page.locator('#apply-target')).to_be_enabled()
    page.locator('#apply-target').click()
    page.wait_for_function("document.getElementById('status').textContent.includes('保持')")
    state=json.load(urlopen(BASE+'/api/state'))
    assert abs(math.degrees(state['joints']['arm_right_R7_Joint']['position'])-3)<.001
    assert abs(math.degrees(state['joints']['arm_right_R6_Joint']['position'])-.25)<.001
    page.locator('#stop').click()
    expect(page.locator('#ownership')).to_have_text('未接管')
    page.locator('#release-supported').check()
    page.locator('#disable').click()
    expect(page.locator('#disable')).to_be_disabled()
    assert json.load(urlopen(BASE+'/api/state'))['enabled']==['arm_right_R6_Joint']
    page.locator('#enabled-joints button').click()
    page.locator('#release-supported').check()
    page.locator('#disable').click()
    expect(page.locator('#enabled-joints button')).to_have_count(0)
    assert json.load(urlopen(BASE+'/api/state'))['enabled']==[]
    page.locator('#joint').select_option('arm_left_L3_Joint')
    expect(page.locator('#selected-name')).to_have_text('左臂 J3')
    assert page.evaluate('window.controlViewerDiagnostics.selected')=='arm_left_L3_Joint'
    args.output.parent.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(args.output.with_suffix('.png')),full_page=True)
    page.set_viewport_size({'width':390,'height':844})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
    page.screenshot(path=str(args.output)+'-mobile.png',full_page=True)
    page.route('**/api/state',lambda route:route.abort())
    expect(page.locator('#connection')).to_have_text('控制连接中断')
    assert page.locator('#enable').is_disabled() and page.locator('#apply-target').is_disabled()
    assert not errors,errors
    args.output.with_suffix('.json').write_text(json.dumps({'simulated_only':True,'hardware_commands':0,'browser_errors':errors,'tested':['14 joint selection','model meshes','preview without commands','claim','enable','absolute target','multiple enabled joints','3 degree target while other holds','stop revokes control','disable','mobile width','connection loss'],'simulated_delta_degrees':delta},ensure_ascii=False,indent=2)+'\n')
    browser.close()
print('Simulation browser workflow passed; 0 hardware commands.')
