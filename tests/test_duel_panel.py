"""Exercise the packaged local web surface through Qt's actual WebChannel and navigation."""
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
if os.environ.get('QT_QPA_PLATFORM') == 'offscreen':
    os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu')

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

import test_tactical_central_room as relay_fixture
from wows_training.desktop.duel_panel import DuelPanel, snapshot_loadout
from wows_training.desktop.duel_room import DuelRoomController
from wows_training.desktop.main_window import MainWindow
from wows_training.desktop.navigation import DUEL_PAGE, QUERY_PAGE
from wows_training.duel_achievements import card_key
from wows_training.duel_card_rating import project_duel_cards
from wows_training.duel_engine import CATALOG, DEFAULT_ACHIEVEMENTS, DEFAULT_SHIPS, DuelGame, _Card
from wows_training.duel_match import DuelMatchConfig, command_limits
from wows_training.duel_recovery import damage_ship


def example_profile():
    ships = [dict(ship_id=CATALOG[key].ship_id, tier=10, battles=180,
                  ship_battle_power=28000 if key == 'cape' else 0)
             for key in ('cape', *(k for k in DEFAULT_SHIPS if k != 'cape'), 'citadel')]
    profile = dict(account_status='ok', region='asia', account_id='100', mode='pvp',
                   snapshot_id='paper-9', nickname='演习账号', ships=ships)
    project_duel_cards(profile['ships'], 'pvp', profile)
    return profile


class DuelPanelTests(unittest.TestCase):
    relay = relay_fixture.TacticalCentralRoomTests.relay

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, check, seconds=8):
        deadline = time.monotonic() + seconds
        while not check() and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertTrue(check())

    def js(self, expression):
        answers = []
        self.panel.page.runJavaScript(expression, answers.append)
        self.wait_for(lambda: bool(answers))
        return answers[0]

    def release_window(self):
        self.win.close()
        self.win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def test_native_archive_picker_uses_open_skin_and_applies_the_selected_filter(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.query_center_panel.profile = example_profile()
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!document.querySelector('[data-profile-pick]')"))
                self.js("document.querySelector('[data-profile-pick]').click();true")
                self.wait_for(lambda: self.js("!byId('deckButton').disabled && !modal"))
                self.js("byId('deckButton').click();document.querySelector('[data-fleet-filter=cls]').focus();true")
                field = "document.querySelector('[data-fleet-filter=cls]')"
                proxy = self.panel.web.focusProxy() or self.panel.web
                QTest.keyClick(proxy, Qt.Key.Key_Space)
                self.wait_for(lambda: self.js(f"{field}.matches(':open')"))
                self.assertIn('tab-open.webp', self.js(f"getComputedStyle({field}).borderImageSource"))
                self.js(f"{field}.selectedIndex=1;{field}.dispatchEvent(new Event('change',{{bubbles:true}}));true")
                self.wait_for(lambda: self.js("fleetFilter.cls!=='' && filteredCards().every(c=>c.ship_class===fleetFilter.cls)"))
            finally:
                self.release_window()

    def test_loan_fleet_guided_exercise_through_actual_table_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.resize(1280, 820)
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None and self.js("!!bridge && modal==='fleet'"))
                self.js("document.querySelector('[data-lesson-entry]').click();true")

                def wait_step(step):
                    self.wait_for(lambda: self.js("view?.lesson?.step===" + json.dumps(step) + " && !modal && !overlayClosing"))

                def click(selector):
                    self.assertTrue(self.js(f"""(()=>{{let n=document.querySelector({json.dumps(selector)});
                        if(!n||n.disabled)return false;n.click();return true}})()"""))

                wait_step('command')
                self.assertTrue(self.js("""(() => {
                    const bold=[...byId('lessonText').querySelectorAll('strong')];
                    return ['指挥','本回合补给上限'].every(key=>bold.some(n=>n.textContent===key &&
                        Number(getComputedStyle(n).fontWeight)>=700))
                        && bold.some(n=>n.textContent.includes('2 点') && getComputedStyle(n).display==='inline');
                })()"""))
                self.assertTrue(self.js("!!byId('playerHUD').querySelector('.flag-command.lesson-focus')"))
                self.assertFalse(self.panel.mapping_saved)
                click('#exitMatch')
                self.wait_for(lambda: self.js("modal==='leave'"))
                click('[data-modal=stayInMatch]')
                wait_step('command')
                old_id = self.panel.lesson.id
                click('#lessonRestart')
                self.wait_for(lambda: self.js("view.lesson.id!==" + json.dumps(old_id)))
                wait_step('command')
                with self.assertRaises(ValueError):
                    self.panel.dispatch(dict(type='lessonRead',lesson_id=old_id,step='command'))
                click('#playerHUD .flag-command')
                wait_step('deploy')
                revision = self.panel.solo.revision
                other = self.js("my().hand.find(c=>c.uid!==view.lesson.cruiser).uid")
                click(f'#hand [data-uid="{other}"]')
                self.assertEqual(self.panel.solo.revision, revision)
                proxy = self.panel.web.focusProxy() or self.panel.web
                click('#lessonPrimary')
                self.assertTrue(self.js("document.activeElement.matches('#hand .lesson-focus')"))
                QTest.keyClick(proxy, Qt.Key.Key_Return)
                self.wait_for(lambda: self.js("!!byId('rightRail').querySelector('[data-cmd=play].lesson-focus')"))
                click('#lessonPrimary')
                self.assertTrue(self.js("document.activeElement.matches('[data-cmd=play]')"))
                QTest.keyClick(proxy, Qt.Key.Key_Return)
                wait_step('firepower')
                self.assertEqual(self.js("my().energy"), self.js("my().max_energy"))
                self.assertTrue(self.js("my().board[0].sector==='home'"))
                click('#allyRow .attack.lesson-focus')
                wait_step('health')
                click('#allyRow .hp.lesson-focus')
                wait_step('belt')
                click('#lessonPrimary')
                self.wait_for(lambda: self.js("modal==='detail' && activeDialog().querySelector('.belt-study')?.textContent.includes('7%')"))
                click('[data-modal=readBelt]')
                wait_step('end')
                click('#rightRail [data-cmd="endPlain"]')
                wait_step('reserve')
                self.assertTrue(self.js("my().reserve===1 && !!byId('playerHUD').querySelector('.flag-reserve.lesson-focus')"))
                self.assertTrue(self.js("byId('unlocatedFleet').hidden && enemy().board.length===0"))
                click('#lessonPrimary')
                wait_step('sortie')
                click('#rightRail [data-cmd="contest"]')
                click('#rightRail [data-dispatch-point=B]')
                self.assertTrue(self.js("document.querySelector('[data-contest-ship]').textContent.includes('2 指挥')"))
                click('#rightRail [data-contest-ship]')
                wait_step('approach')
                click('#rightRail [data-cmd="endPlain"]')
                wait_step('radar')
                self.assertTrue(self.js("DuelSectors.here()==='B' && my().board[0].sector==='B'"))

                def unknown_fleet_visible():
                    return self.js("""(() => {
                        const note=byId('unlocatedFleet'), back=note?.querySelector('.unlocated-back:not([hidden])');
                        if (!back || note.hidden) return false;
                        const r=note.getBoundingClientRect(), size=back.getBoundingClientRect();
                        const overlaps=n=>{const b=n.getBoundingClientRect();return b.width>0&&b.height>0&&
                            Math.min(r.right,b.right)>Math.max(r.left,b.left)+1&&
                            Math.min(r.bottom,b.bottom)>Math.max(r.top,b.top)+1};
                        return size.width>12 && size.height>12 &&
                            r.left>=0 && r.right<=innerWidth+1 && r.top>=0 && r.bottom<=innerHeight+1 &&
                            getComputedStyle(back).backgroundImage.includes('contact-back.webp') &&
                            note.textContent.includes('未定位敌舰') && byId('unlocatedCount').textContent==='1' &&
                            !note.closest('[data-slot]') && !note.querySelector('[data-uid],[data-slot],[data-bearing]') &&
                            !byId('enemyRow').querySelector('.board-card,.unspotted-card') &&
                            ![...document.querySelectorAll('#enemyRow .slot,#rightRail button,#sectorBar button,#opponentHUD,#lessonBar')].some(overlaps);
                    })()""")

                self.assertEqual(self.js("JSON.stringify(enemy().board)"), '[{"hidden":true}]')
                self.assertTrue(self.js("!view.lesson.target && !view.conquest.contacts.some(c=>c.side!==seat && c.status==='spotted')"))
                self.assertFalse(self.js("byId('unlocatedFleet').textContent.includes('基林')"))
                self.wait_for(unknown_fleet_visible)
                old_min, old_max = self.panel.web.minimumWidth(), self.panel.web.maximumWidth()
                try:
                    self.panel.web.setFixedWidth(690)
                    self.wait_for(lambda: self.js("innerWidth<=700") and unknown_fleet_visible())
                finally:
                    self.panel.web.setMinimumWidth(old_min)
                    self.panel.web.setMaximumWidth(old_max)
                self.wait_for(lambda: self.js("innerWidth>700") and unknown_fleet_visible())
                click('#allyRow .lesson-focus')
                click('#rightRail [data-ability="radar"]')
                wait_step('contacts')
                self.assertTrue(self.js("""byId('unlocatedFleet').hidden &&
                    byId('enemyRow').querySelector('.board-card')?.textContent.includes('基林')"""))
                click('#lessonPrimary')
                self.wait_for(lambda: self.js("modal==='chart' && !!activeDialog().querySelector('.chart-contact.spotted .contact-label')"))
                self.assertIn('基林',self.js("activeDialog().querySelector('.map-plate.large').textContent"))
                click('[data-lesson-chart-read]')
                wait_step('shoot')
                click('#allyRow .lesson-focus')
                self.assertTrue(self.js("""(() => {
                    const rounds = view.attack_previews[view.lesson.cruiser][view.lesson.target].shells;
                    return byId('lessonText').textContent.includes('AP '+rounds.AP.damage+' 点、HE '+rounds.HE.damage+' 点');
                })()"""))
                click('#rightRail [data-shell-pick="HE"]')
                self.assertTrue(self.js("view.lesson.step==='shoot' && document.querySelector('[data-shell-pick=HE]').getAttribute('aria-pressed')==='true'"))
                click('#rightRail [data-shell-pick="AP"]')
                click('#enemyRow .lesson-focus')
                wait_step('set_trap')
                click('#hand .lesson-focus')
                click('#rightRail [data-cmd="set"]')
                wait_step('hold')
                click('#rightRail [data-cmd="endPlain"]')
                wait_step('react')
                self.assertEqual(self.panel.solo.phase,'reaction')
                click('#rightRail [data-cmd="react"]')
                wait_step('scout')
                self.assertGreater(self.panel.lesson.damage, 0)
                click('#hand .lesson-focus')
                click('#rightRail [data-cmd="play"]')
                wait_step('dispatch')
                click('#rightRail [data-cmd="contest"]')
                click('#rightRail [data-dispatch-point=C]')
                click('#rightRail [data-contest-ship]')
                self.wait_for(lambda: self.js("['sail','map_control'].includes(view.lesson.step)"))
                for _ in range(12):
                    if self.js("view.lesson.step==='map_control'"):break
                    revision=self.panel.solo.revision
                    click('#rightRail [data-cmd="endPlain"]')
                    self.wait_for(lambda: self.js("view.revision>"+str(revision)))
                wait_step('map_control')
                click('#lessonPrimary')
                self.wait_for(lambda: self.js("modal==='chart' && !!activeDialog().querySelector('.chart-study')"))
                self.assertIn('秒',self.js("activeDialog().querySelector('.chart-study').textContent"))
                click('[data-lesson-chart-read]')
                wait_step('maneuver')
                self.assertTrue(self.js("DuelSectors.here()===view.lesson.point && view.lesson.point==='C'"))
                click('#allyRow .lesson-focus')
                click('#rightRail [data-cmd="reposition"]')
                click('#allyRow [data-reposition-lane]:not(:disabled)')
                wait_step('torpedo')
                self.assertTrue(self.panel.lesson.scout.equipment.evading)
                self.assertEqual(self.panel.solo.conquest.sites[self.panel.lesson.point]['owner'],0)
                self.assertNotEqual(self.panel.solo.phase,'finished')
                click('#allyRow .lesson-focus')
                click('#rightRail [data-ability="torpedo"]')
                click('#enemyRow [data-torpedo-lane]:not(:disabled)')
                click('#rightRail [data-cmd="fireTorpedoes"]')
                wait_step('reload')
                self.assertIn('装填', self.js("byId('lessonText').textContent"))
                click('#lessonPrimary')
                wait_step('return')
                click('#rightRail [data-cmd="contest"]')
                click('#rightRail [data-dispatch-point=home]')
                self.assertTrue(self.js("document.querySelector('[data-contest-ship]').textContent.includes('返港')"))
                click('#rightRail [data-contest-ship]')
                self.wait_for(lambda:self.js("['homebound','harbor_ready'].includes(view.lesson.step)"))
                for _ in range(6):
                    if self.js("view.lesson.step==='harbor_ready'"):break
                    revision=self.panel.solo.revision
                    click('#rightRail [data-cmd=endPlain]')
                    self.wait_for(lambda:self.js("view.revision>"+str(revision)))
                wait_step('harbor_ready')
                self.assertTrue(self.js("DuelSectors.here()==='home' && my().board.find(c=>c.uid===view.lesson.scout)?.sector==='home'"))
                click('#lessonPrimary')
                wait_step('battle')
                game=self.panel.solo
                # Use ordinary controls and the real opponent timer for the entire match.
                # Only shorten the delay between opponent animations in this test.
                qt_start=self.panel.timer.start
                with patch.object(self.panel.timer, 'start', side_effect=lambda delay: qt_start(1)):
                    for _ in range(100):
                        self.wait_for(lambda: game.actor==0 or game.phase=='finished')
                        if game.phase=='finished':break
                        revision=game.revision
                        self.wait_for(lambda: self.js(f"view.revision==={revision} && view.actor===seat"))
                        command='pass' if game.phase=='reaction' else 'endPlain'
                        click(f'#rightRail [data-cmd="{command}"]')
                        self.wait_for(lambda: game.revision>revision)
                self.assertEqual(game.phase,'finished')
                self.wait_for(lambda: self.js("view.lesson.step==='complete' && modal==='finish'"))
                self.assertEqual(self.js("activeDialog().querySelector('.lesson-debrief strong').textContent"), '新手教学完成')
                self.assertIn(game.winner,(0,1,'draw'))
                self.assertTrue(game.victory_reason)
                click('[data-modal=home]')
                self.wait_for(lambda: self.js("!view && byId('lessonBar').hidden"))
                self.assertFalse(self.panel.history_path.exists())
                self.assertFalse(self.panel.pref_path.exists())
                self.assertTrue(self.js("byId('soloButton').disabled"))
                click('#lessonStart')
                wait_step('command')
                click('#exitMatch')
                self.wait_for(lambda: self.js("modal==='leave'"))
                click('[data-modal=confirmExit]')
                self.wait_for(lambda: self.js("!view && !modal && !overlayClosing"))
                self.assertIsNone(self.panel.lesson)
            finally:
                self.release_window()

    def test_tutorial_chapter_navigation_and_readable_scrolling(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.resize(1410, 900)
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None)
                self.wait_for(lambda: self.js("!!window.DuelUI"))
                self.js("closeDialog(true); byId('rulesButton').click(); true")
                self.wait_for(lambda: self.js("modal==='rules' && !!byId('manualChapter')"))
                self.assertTrue(self.js("""(() => {
                    const term=activeDialog().querySelector('button[data-term="行动回合"]');
                    term.focus();
                    term.dispatchEvent(new FocusEvent('focusin',{bubbles:true}));
                    const note=document.getElementById('duelTermNote');
                    const title=note.querySelector('b'),body=note.querySelector('span');
                    const open=!note.hidden && note.textContent.includes('20 秒') &&
                        term.getAttribute('aria-describedby')===note.id &&
                        getComputedStyle(note).userSelect==='none' &&
                        getComputedStyle(body,'::selection').backgroundColor==='rgba(0, 0, 0, 0)' &&
                        parseFloat(getComputedStyle(title).fontSize)>parseFloat(getComputedStyle(body).fontSize);
                    term.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
                    return open && note.hidden && modal==='rules';
                })()"""))
                self.assertEqual(self.js("document.querySelectorAll('[data-manual-jump]').length"), 13)
                self.assertTrue(self.js("document.querySelector('[data-manual-step=\"-1\"]').disabled"))
                self.js("document.querySelector('[data-manual-step=\"1\"]').click(); true")
                self.assertEqual(self.js("byId('manualChapter').textContent"), '牌面数字')
                self.assertTrue(self.js("reducedFx() || !!byId('manualSpread').nextElementSibling?.matches('.book-turn')"))
                self.assertTrue(self.js("document.querySelector('.manual-example').textContent.includes('+2/+3')"))
                self.js("document.querySelector('[data-manual-jump=\"4\"]').click(); true")
                self.assertEqual(self.js("byId('manualChapter').textContent"), '主炮弹种')
                self.assertTrue(self.js("['AP','HE','SAP'].every(shell=>byId('manualSpread').textContent.includes(shell))"))
                self.assertTrue(self.js("['劳里亚','米诺陶','114 mm','101 mm'].every(term=>activeDialog().querySelector('.manual-example').textContent.includes(term))"))
                self.js("document.querySelector('[data-manual-jump=\"5\"]').click(); true")
                self.assertEqual(self.js("byId('manualChapter').textContent"), '隐蔽与先制')
                self.assertTrue(self.js("byId('manualSpread').textContent.includes('雷达')"))
                self.js("document.querySelector('[data-manual-jump=\"6\"]').click(); true")
                self.assertEqual(self.js("byId('manualChapter').textContent"), '散布与装填')
                self.assertTrue(self.js("['速射压制','光荣','克里姆林'].every(name=>byId('manualSpread').textContent.includes(name))"))
                self.js("document.querySelector('[data-manual-jump=\"8\"]').click(); true")
                self.assertEqual(self.js("byId('manualChapter').textContent"), '特殊舰装与 F 键')
                self.assertTrue(self.js("['丰后','威斯康星','西伯利亚','自由','卡斯蒂利亚','拉菲'].every(name=>byId('manualSpread').textContent.includes(name))"))
                self.js("document.querySelector('[data-manual-jump=\"12\"]').click(); true")
                self.assertTrue(self.js("document.querySelector('[aria-current=page]').textContent.includes('据点与胜负')"))
                self.assertTrue(self.js("document.querySelector('.manual-example').textContent.includes('362')"))
                self.assertTrue(self.js("document.querySelector('[data-manual-step=\"1\"]').disabled"))
                self.js("document.querySelector('.manual-right').focus(); document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowLeft',bubbles:true,cancelable:true})); true")
                self.assertEqual(self.js("byId('manualChapter').textContent"), '潜艇与探测')
                self.assertTrue(self.js("document.activeElement.matches('.manual-right')"))
                self.panel.web.setFixedWidth(690)
                self.wait_for(lambda: self.js("innerWidth<=760"))
                self.js("document.querySelector('[data-manual-jump=\"10\"]').click(); true")
                self.assertTrue(self.js("reducedFx() || !!document.querySelector('.manual-stage > .single-leaf')"))
                self.assertTrue(self.js("""(() => {
                    if(reducedFx())return true;
                    const spread=byId('manualSpread'),stage=spread.parentElement;
                    const paper=getComputedStyle(stage),backs=stage.querySelectorAll('.back-print');
                    const offsets=new Set();
                    if(!backs.length)return false;
                    for(const back of backs){
                        const skin=getComputedStyle(back,'::before');
                        if(skin.backgroundImage!==paper.backgroundImage || skin.backgroundSize!==paper.backgroundSize ||
                            Math.abs(parseFloat(skin.width)-spread.offsetWidth)>1 ||
                            Math.abs(parseFloat(skin.height)-spread.offsetHeight)>1)return false;
                        offsets.add(skin.left);
                    }
                    return offsets.size===backs.length;
                })()"""))
                self.assertTrue(self.js("byId('manualSpread').scrollHeight > byId('manualSpread').clientHeight"))
                self.assertTrue(self.js("document.querySelector('.manual-left').getBoundingClientRect().top >= document.querySelector('.manual-right').getBoundingClientRect().bottom"))
                self.assertTrue(self.js("!activeDialog().matches('[hidden]') && document.querySelector('.manual-footer').getBoundingClientRect().bottom<=innerHeight"))
                self.win.motion.set_enabled(False, persist=False)
                self.wait_for(lambda: self.js("reducedFx()"))
                self.assertFalse(self.js("!!document.querySelector('.book-turn')"))
                self.js("document.querySelector('[data-manual-step=\"1\"]').click(); true")
                self.assertFalse(self.js("!!document.querySelector('.book-turn')"))
            finally:
                self.release_window()

    def test_harbor_rotates_mapped_ship_cards_and_pauses_behind_dialog(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.query_center_panel.profile = example_profile()
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None)
                self.wait_for(lambda: self.js("Boolean(document.querySelector('[data-profile-pick=paper-9]'))"))
                self.assertFalse(self.js("!!albumTimer || !!heroDeck.querySelector('button')"))
                self.assertEqual(self.js("home.querySelector('.home-title > p').textContent"), '风味wows水表卡牌对战小游戏')
                self.js("document.querySelector('[data-profile-pick=paper-9]').click(); true")
                self.wait_for(lambda: self.js("!!albumTimer && !home.inert"))
                self.wait_for(lambda: self.js("byId('albumCorner').firstElementChild?.offsetHeight > 48"))
                self.assertEqual(set(json.loads(self.js("JSON.stringify(albumKeys)"))), {*DEFAULT_SHIPS, 'citadel'})
                first = self.js("featured")
                self.wait_for(lambda: self.js("!!albumTurn && featured!==" + json.dumps(first)))
                self.assertEqual(self.js("document.querySelectorAll('#albumName').length"), 1)
                self.assertTrue(self.js("!!heroDeck.querySelector('.album-outgoing[aria-hidden=true]')"))
                self.assertEqual(self.js("""(() => {
                    const {enter,exit,outgoing}=albumTurn;
                    const backs=[...heroDeck.querySelectorAll('.album-back')];
                    enter.pause();exit.pause();
                    // Include decorative sheets in Chromium's paint-order hit test.
                    for(const node of [...backs,outgoing])node.style.pointerEvents='auto';
                    outgoing.inert=false;
                    try {
                        const checked=new Set();
                        for(const ms of [30,150,270,390]){
                            enter.currentTime=ms;exit.currentTime=ms;
                            if(getComputedStyle(album).opacity!=='1')return 'transparent face at '+ms;
                            for(const face of [album,outgoing]){
                                const rect=face.getBoundingClientRect();
                                for(const x of [.2,.4,.6,.8]){
                                    const layers=document.elementsFromPoint(rect.x+rect.width*x,rect.y+rect.height*.55);
                                    const faceIndex=layers.indexOf(face);
                                    if(faceIndex<0)continue;
                                    for(const back of backs){
                                        const sheetIndex=layers.indexOf(back);
                                        if(sheetIndex>=0){
                                            if(sheetIndex<faceIndex)return back.className+' covers '+face.className+' at '+ms;
                                            checked.add(face);
                                        }
                                    }
                                }
                            }
                        }
                        return checked.size===2?'ok':'missing face/back overlap';
                    }finally{
                        outgoing.inert=true;
                        for(const node of [...backs,outgoing])node.style.removeProperty('pointer-events');
                    }
                })()"""), 'ok')
                self.js("byId('deckButton').click(); true")
                self.wait_for(lambda: self.js("home.inert && !albumTimer && !albumTurn && byId('harborWater').hidden"))
                self.assertTrue(self.js("""(() => {
                    const cover=activeDialog(),hardware=[...cover.querySelectorAll('.folio-hardware')];
                    return getComputedStyle(cover).clipPath==='none' &&
                        getComputedStyle(cover,'::after').clipPath==='none' &&
                        hardware.length===4 && hardware.every(corner=>
                            getComputedStyle(corner).backgroundImage.includes('brass-corner.webp') &&
                            getComputedStyle(corner).pointerEvents==='none');
                })()"""))
                self.js("closeDialog(true); true")
                self.wait_for(lambda: self.js("!home.inert && !!albumTimer"))
                self.win.motion.set_enabled(False, persist=False)
                self.wait_for(lambda: self.js("reducedFx() && !albumTimer && byId('harborWater').hidden"))
                self.win.motion.set_enabled(True, persist=False)
                self.wait_for(lambda: self.js("!reducedFx() && !!albumTimer && !byId('harborWater').hidden"))
                self.win.show_page(QUERY_PAGE)
                self.wait_for(lambda: self.js("!albumTimer && !albumTurn"))
            finally:
                self.release_window()

    def test_archive_card_crossfade_filters_immediately_and_preserves_selection_input(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.query_center_panel.profile = example_profile()
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!document.querySelector('[data-profile-pick]')"))
                self.js("document.querySelector('[data-profile-pick]').click(); true")
                self.wait_for(lambda: self.js("!home.inert && !byId('deckButton').disabled"))
                self.js("byId('deckButton').click();true")
                self.wait_for(lambda: self.js("modal==='deck' && !!byId('fileGrid')?.firstElementChild"))
                self.assertTrue(self.js("reducedFx() || !!byId('fileGrid').querySelector('.archive-appearing')"))
                self.assertTrue(self.js("""(() => {
                    const url=art(filteredCards()[0]);
                    return !!url && DuelArtCache.load(url)===DuelArtCache.load(url);
                })()"""))
                self.assertTrue(self.js("""(() => {
                    const search=byId('fleetSearch');search.focus();
                    for(const query of ['岛风','大和']){
                        search.value=query;search.dispatchEvent(new Event('input',{bubbles:true}));
                    }
                    const grid=byId('fileGrid'),old=grid.parentElement.querySelector('.archive-leaving');
                    return document.activeElement===search && grid.querySelectorAll('[data-deck-card]').length===1 &&
                      !!grid.querySelector('[data-deck-card=dawn]') &&
                      (reducedFx()||old?.inert && old.getAttribute('aria-hidden')==='true' && !old.querySelector('[data-deck-card]') &&
                        getComputedStyle(old.querySelector('.photo-sheet'),'::after').backgroundImage.includes('pocket-stock.webp'));
                })()"""))
                self.js("byId('fileGrid').querySelector('[data-deck-card=dawn]').click();true")
                self.assertFalse(self.js("!!byId('fileGrid').querySelector('.archive-appearing')"))
                self.win.motion.set_enabled(False, persist=False)
                self.wait_for(lambda: self.js("reducedFx()"))
                self.js("byId('fleetSearch').value='';byId('fleetSearch').dispatchEvent(new Event('input',{bubbles:true}));true")
                self.assertFalse(self.js("!!activeDialog().querySelector('.archive-leaving,.archive-appearing')"))
            finally:
                self.release_window()

    def test_archive_inspector_leaves_page_scroll_draft_and_focus_in_place(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            profile = example_profile()
            existing_ids = {row['ship_id'] for row in profile['ships']}
            extra_ids = list(dict.fromkeys(card.ship_id for card in CATALOG.values()
                                           if card.kind == 'ship' and card.ship_id not in existing_ids))[:18]
            profile['ships'].extend(dict(ship_id=ship_id, tier=10, battles=180) for ship_id in extra_ids)
            project_duel_cards(profile['ships'], 'pvp', profile)
            career = self.win.query_center_panel.career
            self.win.resize(1140, 740)
            self.win.show()
            try:
                with (patch.object(career, 'list_profiles', return_value=[dict(profile, status='ok', modes=['pvp'])]),
                      patch.object(career, 'profile', return_value=profile),
                      patch('wows_training.desktop.duel_panel.player_ratings', return_value=dict(
                          achievement_gallery=[dict(id='numbers_top10', status='earned')],
                      ))):
                    self.win.show_page(DUEL_PAGE)
                    self.wait_for(lambda: self.panel.web is not None)
                    self.wait_for(lambda: self.js("Boolean(document.querySelector('[data-profile-pick=paper-9]'))"))
                    self.js("document.querySelector('[data-profile-pick=paper-9]').click(); true")
                    self.wait_for(lambda: self.js("earnedTitles.has('achievement_numbers_top10') && byId('modal').hidden"))
                self.assertTrue(self.js("""
                    byId('deckButton').click();
                    const remaining=maximumRoster()-deckDraft.ships.size;
                    for(const card of filteredCards().filter(c=>!deckDraft.ships.has(c.key)).slice(0,remaining))deckClick(card.key);
                    document.querySelector('[data-paging="1"]').click();
                    (() => {
                        if(reducedFx())return true;
                        const stage=byId('fileGrid').parentElement,turn=stage.querySelector('.book-turn');
                        const hasPocket=sheet=>{
                            const lip=getComputedStyle(sheet,'::after');
                            return lip.content!=='none' && lip.visibility==='visible' && parseFloat(lip.height)>0 &&
                                lip.backgroundImage.includes('pocket-stock.webp');
                        };
                        const sides=['.book-stationary','.book-strip .book-print:not(.back-print)','.back-print'];
                        return turn?.inert && turn.querySelectorAll('.file-card').length<=byId('fileGrid').children.length*3 &&
                            sides.every(side=>{
                                const photos=turn.querySelectorAll(side+' .photo-sheet');
                                return photos.length>0 && [...photos].every(hasPocket);
                            }) &&
                            turn.getAnimations({subtree:true}).some(a=>a.effect?.target?.matches('.book-strip'));
                    })()
                """))
                self.wait_for(lambda: self.js("fleetFilter.page===1 && !!byId('fileGrid').querySelector('.deck-card') && !byId('fileGrid').querySelector('.deck-info')"))
                self.assertTrue(self.js("""
                    byId('fileGrid').querySelector('.deck-card:not(.in-deck)').click();
                    window.saved = {
                        archive: activeDialog(), grid: byId('fileGrid'), draft: deckDraft, swap: deckSwap,
                        anchor: byId('fileGrid').querySelector('.deck-card'), page: byId('filePage').textContent,
                        roster: byId('swappableRoster'),
                    };
                    saved.grid.style.maxHeight='100px';
                    saved.grid.scrollTop=32;
                    saved.scroll=saved.grid.scrollTop;
                    saved.roster.scrollTop=50;
                    saved.rosterScroll=saved.roster.scrollTop;
                    saved.anchor.querySelector('.photo-sheet').click();
                    saved.scroll>0 && saved.rosterScroll>0 && Boolean(saved.swap)
                """))
                self.assertTrue(self.js("""
                    saved.archive.isConnected && saved.archive.inert &&
                    saved.archive.getAttribute('aria-hidden')==='true' &&
                    activeDialog().parentElement.matches('.deck-detail-layer') &&
                    document.querySelectorAll('#modal [aria-modal=true]').length===1 &&
                    activeDialog().contains(document.activeElement)
                """))
                self.assertTrue(self.js("""
                    const backTab=new KeyboardEvent('keydown',{key:'Tab',shiftKey:true,bubbles:true,cancelable:true});
                    document.activeElement.dispatchEvent(backTab);
                    backTab.defaultPrevented && document.activeElement.matches('[data-modal=dismissDetail]')
                """))
                self.js("window.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',cancelable:true})); true")
                self.wait_for(lambda: self.js("modal==='deck'"))
                self.assertTrue(self.js("""
                    activeDialog()===saved.archive && !saved.archive.inert &&
                    saved.archive.getAttribute('aria-modal')==='true' &&
                    byId('fileGrid')===saved.grid && byId('filePage').textContent===saved.page &&
                    saved.grid.scrollTop===saved.scroll && deckDraft===saved.draft && deckSwap===saved.swap &&
                    byId('swappableRoster')===saved.roster && saved.roster.scrollTop===saved.rosterScroll &&
                    document.activeElement===saved.anchor
                """))
                self.js("document.querySelector('[data-deck-tab=achievement]').click(); true")
                self.assertTrue(self.js("""
                    window.achievementAnchor=byId('fileGrid').querySelector('[data-deck-card=achievement_numbers_top10]');
                    achievementAnchor.focus(); achievementAnchor.dispatchEvent(new KeyboardEvent('keydown',{key:'f',bubbles:true}));
                    activeDialog().querySelector('h2').textContent.includes('海王')
                """))
                self.js("activeDialog().querySelector('[data-modal=dismissDetail]').click(); true")
                self.wait_for(lambda: self.js("modal==='deck' && document.activeElement===achievementAnchor"))
                self.js("document.querySelector('[data-deck-tab=support]').click(); true")
                self.assertTrue(self.js("""
                    window.supportAnchor=byId('fileGrid').querySelector('[data-deck-card]');
                    supportAnchor.click();
                    activeDialog().parentElement.matches('.deck-detail-layer')
                """))
                self.js("activeDialog().parentElement.click(); true")
                self.wait_for(lambda: self.js("modal==='deck' && document.activeElement===supportAnchor"))
            finally:
                self.release_window()

    def test_web_channel_career_duel_deck_persistence_and_navigation(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.assertIsNone(self.panel.web)
                self.win.query_center_panel.profile = example_profile()
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None)
                self.wait_for(lambda: self.js("Boolean(document.querySelector('[data-profile-pick=paper-9]'))"))
                self.assertTrue(self.js("document.getElementById('soloButton').disabled"))
                self.assertFalse(self.js("Boolean(document.querySelector('[data-profile-pick=""]'))"))
                self.wait_for(lambda: self.js("document.getElementById('albumHull').naturalWidth>1"))
                # Follow the same art resolver as the hand, inspector and archive.
                # Decode the actual packaged files through Qt's local browser.
                self.js(r"""
                    const printed = [...catalogIndex.values()].filter(c => c.kind !== 'ship');
                    const merits = printed.filter(c => c.achievement_id && !cardArtPath(c.key));
                    window.artCheck = {missing: merits.filter(c =>
                      !art(c).startsWith('ability_art/') || !DuelAbilityArt.caption(c.achievement_id)
                    ).map(c => c.key)};
                    const highRank = printed.filter(c => c.achievement_id && ['金', '红'].includes(c.rarity));
                    if (new Set(highRank.map(art)).size !== highRank.length) {
                      window.artCheck.missing.push('high-rarity achievement covers must be independent');
                    }
                    const stock = ['common','uncommon','rare','epic','legendary','mythic']
                        .map(tier => 'card_plates/achievement-'+tier+'.webp');
                    const files = new Set([...printed.map(art), ...stock, 'duel_equipment_icons.webp',
                         'card_plates/vintage-folio.webp', 'card_plates/folio-paper.webp']);
                    for(const mark of ['division-crest','anchor-avatar',...Object.values(archiveRanks).map(([color])=>'ribbon-'+color)])
                        files.add('folio_art/'+mark+'.webp');
                    for(const name of ['smoke','wake','splash','repair','sonar-pulse','hydro','radar','torpedo'])
                        files.add('native_fx/'+name+'.webp');
                    for (const ship of catalogIndex.values()) {
                      for (const ability of ship.abilities || []) {
                        const icon = DuelAbilityArt.icon(ability, ship);
                        if (!icon) window.artCheck.missing.push(ship.key + '/' + ability.key);
                        const scene = icon.match(/url\(([^)]+)\)/);
                        if (scene) files.add(scene[1]);
                      }
                    }
                    Promise.all([...files].map(src => {
                      const img = new Image(); img.src = src;
                      return img.decode().catch(() => window.artCheck.missing.push(src));
                    })).then(() => window.artCheck.done = true);
                    true
                """)
                self.wait_for(lambda: self.js("window.artCheck?.done === true"))
                self.assertEqual(self.js("JSON.stringify(window.artCheck.missing)"), '[]')
                self.js("document.querySelector('[data-profile-pick=paper-9]').click(); true")
                self.wait_for(lambda: self.panel.selected_fleet == 'paper-9')
                self.wait_for(lambda: self.js("!document.getElementById('soloButton').disabled && "
                                              "document.getElementById('modal').hidden"))
                self.assertTrue(self.js("document.getElementById('fleet').value==='paper-9'"))
                self.js("feature('cape'); true")
                self.wait_for(lambda: self.js("byId('album').dataset.rarity==='金' && !byId('album').querySelector('.rarity-badge')"))
                self.assertIn('5', self.js("document.getElementById('albumStats').textContent"))
                self.js("document.getElementById('deckButton').click(); true")
                self.assertEqual(set(json.loads(self.js("JSON.stringify(Array.from(document.querySelectorAll("
                                                       "'#fileGrid [data-deck-card]'),b=>b.dataset.deckCard))"))),
                                 {*DEFAULT_SHIPS, 'citadel'})
                self.js(
                        "document.querySelector('[data-deck-card=dawn]').click(); "
                        "document.querySelector('[data-deck-card=citadel]').click(); "
                        "document.querySelector('[data-modal=saveDeck]').click(); true")
                self.wait_for(lambda: 'citadel' in self.panel.lineup)
                self.js("safeSend({type:'audio',audio:{muted:true,master:.31,sfx:.42}}); true")
                self.wait_for(lambda: self.panel.audio['master'] == .31)
                saved = json.loads((Path(directory) / 'duel-deck.json').read_text())
                self.assertEqual(set(saved), {'lineup', 'achievements', 'audio', 'mapped_account'})
                self.assertEqual(saved['mapped_account'], ['asia', '100'])
                restored = DuelPanel(self.win)
                self.assertEqual(restored.lineup, self.panel.lineup)
                self.assertEqual(restored.audio, {'muted':True, 'master':.31, 'sfx':.42})
                self.assertEqual(restored.get_audio()['buttons'], .70)
                restored.deleteLater()
                self.js("document.getElementById('roomButton').click(); true")
                self.wait_for(lambda: self.panel.lobby is not None and self.panel.lobby.isVisible())
                self.assertFalse(any(self.panel.room.ready))
                self.assertEqual(self.panel.lobby.rules.currentData(), 'career')
                self.assertIsNone(self.panel.lobby.findChild(QLabel, 'duelLobbySub'))
                self.panel.lobby.rules.setCurrentIndex(self.panel.lobby.rules.findData('standard'))
                self.assertEqual(self.panel.lobby.rules.currentData(), 'standard')
                self.panel.lobby.reject()

                messages = []
                self.panel.bridge.changed.connect(lambda message: messages.append(json.loads(message)))
                with (patch('wows_training.desktop.duel_panel.secrets.randbelow', return_value=0),
                      patch.object(self.panel, '_schedule_bot')):
                    self.js("byId('soloButton').click(); true")
                    self.assertEqual(self.js("document.querySelector('[data-solo-difficulty]').value"), 'cadet')
                    self.assertIn('普通×5、罕见×1', self.js("byId('soloMatchNote').textContent"))
                    self.assertIn('最多 2 张成就牌', self.js("byId('soloMatchNote').textContent"))
                    self.js("document.querySelector('[data-match-option=hp_percent]').value='100'; "
                            "document.querySelector('[data-modal=startSolo]').click(); true")
                    self.assertIsNone(self.panel.solo)
                    self.wait_for(lambda:self.js("modal==='deck' && !byId('saveFleet').disabled"))
                    self.js("byId('saveFleet').click();true")
                    self.wait_for(lambda: self.panel.solo is not None)
                    self.wait_for(lambda: self.js("Boolean(document.querySelector('[data-modal=keep]'))"))
                    player = self.panel.solo._players[0]
                    self.assertEqual(len(player.hand) + len(player.deck), 18)
                    self.assertFalse(any(c.spec.kind == 'achievement' for c in [*player.hand, *player.deck]))
                    ships = [c.spec for c in [*player.hand, *player.deck] if c.spec.key == 'cape']
                    self.assertEqual([(c.rarity, c.attack, c.hp) for c in ships], [('金', 5, 6)])
                    rival = self.panel.solo._players[1]
                    self.assertCountEqual([c.spec.rarity for c in rival.hand + rival.deck if c.spec.kind=='ship'],
                                          list('白白白白白绿'))
                    self.assertCountEqual([c.spec.rarity for c in rival.hand + rival.deck if c.spec.kind=='achievement'],
                                          ['白', '白'])
                    revision = self.panel.solo.revision
                    duplicate = json.dumps(dict(type='action', action={'type': 'mulligan', 'cards': []}, revision=revision))
                    self.js("document.querySelector('[data-modal=keep]').click(); safeSend(" + duplicate + "); true")
                    self.wait_for(lambda: any('已更新' in m.get('message', '') for m in messages))
                    self.assertEqual(self.panel.solo.revision, revision + 1)

                    # Native settings must sync over the audio channel even once a match is active.
                    audio = self.panel.set_audio({'muted': False, 'buttons': .24, 'sfx': 0, 'music': .17})
                    self.wait_for(lambda: self.js("DuelAudio.settings().buttons===.24 && byId('buttonVolume').value==='24'"))
                    self.assertTrue(self.js("DuelAudio.canPlay('click') && !DuelAudio.canPlay('radar')"))
                    self.js("previewCue.value='click'; previewCue.dispatchEvent(new Event('change')); true")
                    self.assertTrue(self.js("!byId('previewSound').disabled"))
                    self.assertEqual((audio['master'], audio['music'], len(self.panel._history())), (.31, .17, 0))
                    with self.assertRaisesRegex(ValueError, '音量'):
                        self.panel.set_audio({'buttons': 2})
                    with (patch.object(self.panel, '_save_preferences', side_effect=OSError('simulated disk error')),
                          self.assertRaises(OSError)):
                        self.panel.set_audio({'buttons': .40})
                    self.assertEqual(self.panel.get_audio(), audio)

                    # A WebChannel slider change saves only that track and keeps native settings.
                    self.js("byId('effectVolume').value='44'; byId('effectVolume').dispatchEvent(new Event('input')); true")
                    self.wait_for(lambda: self.panel.get_audio()['sfx'] == .44)
                    self.panel.set_audio({'buttons': 0})
                    self.wait_for(lambda: self.js("!DuelAudio.canPlay('click') && DuelAudio.canPlay('radar')"))
                    saved_audio = json.loads((Path(directory) / 'duel-deck.json').read_text())['audio']
                    self.assertEqual((saved_audio['buttons'], saved_audio['music'], saved_audio['sfx']), (0, .17, .44))
                    self.assertEqual(self.panel.solo.revision, revision + 1)
                # Replay legal choices to terminal state; repeat UI notifications must not duplicate a result.
                game = self.panel.solo
                self.panel.timer.stop()
                while game.phase != 'finished':
                    game.apply(game.actor, game.bot_action())
                self.panel.publish()
                self.panel.publish()
                self.assertEqual(len(self.panel._history()), 1)
                self.assertEqual(self.panel._history()[0]['ruleset'], 'career')
                self.panel.dispatch({'type':'home'})
                self.wait_for(lambda: self.panel.solo is None)
                self.wait_for(lambda: self.js("!document.getElementById('home').hidden"))
                self.js("document.getElementById('deckButton').click(); document.querySelector('[data-modal=query]').click(); true")
                self.wait_for(lambda: self.win.pages.currentIndex() == QUERY_PAGE)
            finally:
                self.release_window()

    def test_buttons_use_native_volume_with_web_fallback_and_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.panel.set_audio({'master': .26, 'buttons': 1, 'sfx': .37, 'music': .12})
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.js("typeof bridge?.playButtonCue==='function'"))
                self.js("""
                    window.startedSources = 0;
                    const originalStart = AudioBufferSourceNode.prototype.start;
                    AudioBufferSourceNode.prototype.start = function(...args) {
                      startedSources++;
                      return originalStart.apply(this, args);
                    };
                    true
                """)
                with patch.object(self.win.ui_sound, 'play_duel_button', return_value=True) as native:
                    self.js("byId('soundButton').click(); true")
                    self.wait_for(lambda: native.called)
                    cue, gain = native.call_args.args
                    self.assertEqual(cue, 'click')
                    self.assertAlmostEqual(gain, .26 ** .5)
                    self.assertEqual(self.js('startedSources'), 0)

                    native.return_value = False
                    self.js("DuelAudio.preview('confirm'); true")
                    self.wait_for(lambda: self.js('startedSources') == 1)
                    self.assertEqual(native.call_args.args[0], 'confirm')

                    native.reset_mock()
                    native.return_value = True
                    self.assertTrue(self.js("DuelAudio.play('card_select')"))
                    self.wait_for(lambda: native.called)
                    self.assertEqual(native.call_args.args[0], 'card_select')
                    self.assertEqual(self.js('startedSources'), 1)

                    native.reset_mock()
                    self.assertTrue(self.js("DuelAudio.play('card_select',{pan:.14,volume:.64})"))
                    self.wait_for(lambda: self.js('startedSources') == 2)
                    native.assert_not_called()

                    self.js("DuelAudio.setLocalClips({click:DUEL_TACTILE_BANK.click}, []); "
                            "DuelAudio.preview('click'); true")
                    self.wait_for(lambda: self.js('startedSources') == 3)
                    native.assert_not_called()

                    self.assertTrue(self.js("!!DuelAudio.captureStream() && DuelAudio.play('cancel')"))
                    self.wait_for(lambda: self.js('startedSources') == 4)
                    native.assert_not_called()

                    self.panel.set_audio({'master': 0})
                    self.wait_for(lambda: self.js("!DuelAudio.canPlay('click') && !DuelAudio.canPlay('radar')"))
                    self.assertFalse(self.js("DuelAudio.play('click')"))
            finally:
                self.release_window()

    def test_timed_status_sounds_follow_live_turns_and_the_effects_mixer(self):
        from base64 import b64encode
        from io import BytesIO
        import wave
        from test_duel_equipment import battlefield

        cues = ['repair_party', 'engine_boost', 'short_smoke', 'air_launch', 'gun_reload']
        clips = {}
        for i, cue in enumerate(cues):
            bank = BytesIO()
            with wave.open(bank, 'wb') as audio:
                audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                audio.writeframes(b'\x00\x01' * (810+i))
            clips[cue] = b64encode(bank.getvalue()).decode()

        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI && !!bridge"))
                self.panel.solo, _, _ = battlefield(('reef',),('tide',))
                self.panel.publish()
                self.wait_for(lambda:self.js("view?.phase==='main'"))
                self.js("DuelAudio.unlock().then(ok=>window.mixerRunning=ok);true")
                self.wait_for(lambda:self.js("window.mixerRunning===true"))
                self.js("window.timedClips="+json.dumps(clips)+";true")
                self.js("""window.sampleLengths=[];
                    const start=AudioBufferSourceNode.prototype.start;
                    AudioBufferSourceNode.prototype.start=function(...args){
                      if(this.buffer && this.buffer.sampleRate===8000 && this.buffer.length>=810 && this.buffer.length<=814)
                        sampleLengths.push(this.buffer.length);
                      return start.apply(this,args);
                    };
                    window.feedTimed=(events,reduce=true,room='connected')=>{
                      const next=structuredClone(view);
                      next.revision++;
                      const id=next.events.at(-1)?.id||0;
                      next.events.push(...events.map((ev,n)=>({...ev,seat,card:my().board[0].uid,
                        text:'计时舰装',revision:next.revision,id:id+n+1})));
                      DuelUI.receive({...state,view:next,local_audio:timedClips,room_status:room,reduced_motion:reduce});
                    };
                    DuelAudio.setSettings({master:1,sfx:1,buttons:0,music:0,muted:false});
                    window.timedEvent=(key,phase)=>({type:'status',key,timed_phase:phase});
                    window.timedKeys=['timed_heal','timed_boost','timed_smoke','timed_spotter','timed_gun_reload'];
                    feedTimed(timedKeys.map(k=>timedEvent(k,'enabled')));
                    true""")
                self.assertEqual(self.js("sampleLengths.length"), 0)
                self.js("""feedTimed([...timedKeys.map(k=>timedEvent(k,'applied')),
                         {type:'heal',key:'timed_heal',amount:1}]);true""")
                self.assertEqual(json.loads(self.js("JSON.stringify(sampleLengths)")), list(range(810,815)))
                self.js("""DuelUI.receive(state);
                    feedTimed(timedKeys.map(k=>timedEvent(k,'disabled')));
                    feedTimed([timedEvent('timed_smoke','applied')],true,'reconnecting');
                    feedTimed([timedEvent('timed_smoke','applied')],true,'connected');
                    DuelAudio.setSettings({sfx:0,buttons:1});
                    feedTimed([timedEvent('timed_smoke','applied')]);true""")
                self.assertEqual(self.js("sampleLengths.length"),5)
                self.js("""DuelAudio.setSettings({sfx:1,buttons:0});
                    feedTimed([timedEvent('timed_smoke','applied'),timedEvent('timed_smoke','applied')],false);true""")
                self.wait_for(lambda:self.js("sampleLengths.length===7"))
                self.assertEqual(json.loads(self.js("JSON.stringify(sampleLengths.slice(5))")),[812,812])
                self.assertTrue(self.js("""DuelAudio.reset();DuelAudio.setLocalClips({},[]);
                    timedKeys.every(key=>DuelAudio.event(timedEvent(key,'applied'),seat))"""))
            finally:
                self.release_window()

    def test_solo_series_keeps_two_reports_and_reopens_the_next_table(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.query_center_panel.profile = example_profile()
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!document.querySelector('[data-profile-pick]')"))
                self.js("document.querySelector('[data-profile-pick]').click(); true")
                self.wait_for(lambda: self.js("!byId('soloButton').disabled && !modal"))
                with patch.object(self.panel, '_schedule_bot'):
                    self.js("byId('soloButton').click(); document.querySelector('[data-match-option=best_of]').value='3'; "
                            "document.querySelector('[data-solo-difficulty]').value='veteran'; "
                            "document.querySelector('[data-solo-difficulty]').dispatchEvent(new Event('change',{bubbles:true})); true")
                    self.assertIn('稀有×3、史诗×2、传奇×1', self.js("byId('soloMatchNote').textContent"))
                    self.assertIn('海王（神话）', self.js("byId('soloMatchNote').textContent"))
                    self.js("document.querySelector('[data-match-option=honor_count]').value='0'; "
                            "document.querySelector('[data-match-option=honor_count]').dispatchEvent(new Event('change',{bubbles:true})); true")
                    self.assertIn('本局关闭成就牌位', self.js("byId('soloMatchNote').textContent"))
                    self.assertNotIn('海王', self.js("byId('soloMatchNote').textContent"))
                    self.js("document.querySelector('[data-match-option=honor_count]').value='2'; "
                            "document.querySelector('[data-modal=startSolo]').click(); true")
                    self.wait_for(lambda:self.js("modal==='deck' && !byId('saveFleet').disabled"))
                    self.js("byId('saveFleet').click();true")
                    self.wait_for(lambda: self.panel.difficulty=='veteran')
                    self.wait_for(lambda: self.panel.solo is not None)
                    game = self.panel.solo
                    self.assertEqual(game.config.best_of, 3)
                    restored = DuelPanel(self.win)
                    self.assertEqual(restored.difficulty, 'veteran')
                    restored.deleteLater()
                    for n in (1,2):
                        rival = game._players[1]
                        self.assertCountEqual([c.spec.rarity for c in rival.hand + rival.deck if c.spec.kind=='ship'],
                                              list('紫蓝蓝蓝紫金'))
                        game.conquest.remaining_seconds = 0
                        game.conquest.score = [500,450]
                        game._finish_check()
                        self.panel.publish()
                        self.wait_for(lambda: self.js("modal==='finish' && !!document.querySelector('.series-score-slip')"))
                        self.assertIn(f'{n}∶0', self.js("document.querySelector('.series-score-slip').textContent"))
                        if n == 1:
                            self.js("document.querySelector('[data-modal=seriesReady]').click(); true")
                            self.wait_for(lambda: game.series_round == 2 and self.js("view?.series?.round===2 && modal!=='finish'"))
                    self.assertIn('系列赛胜利', self.js("activeDialog().querySelector('h2').textContent"))
                    self.assertFalse(self.js("!!document.querySelector('[data-modal=seriesReady]')"))
                rows = self.panel._history()
                self.assertCountEqual([(r['game_no'],r['own_wins'],r['series_complete']) for r in rows],
                                      [(1,1,0),(2,2,1)])
            finally:
                self.release_window()

    def test_match_exit_requires_confirmation_and_preserves_cancelled_mulligan(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.query_center_panel.profile = example_profile()
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None)
                self.wait_for(lambda: self.js("Boolean(document.querySelector('[data-profile-pick=paper-9]'))"))
                self.js("document.querySelector('[data-profile-pick=paper-9]').click(); true")
                self.wait_for(lambda: self.panel.selected_fleet == 'paper-9')
                self.wait_for(lambda: self.js("Boolean(document.querySelector('#soloButton:not(:disabled)') && document.getElementById('modal').hidden)"))
                self.assertTrue(self.js("document.getElementById('exitMatch').hidden"))

                with (patch('wows_training.desktop.duel_panel.secrets.randbelow', return_value=0),
                      patch.object(self.panel, '_schedule_bot')):
                    self.js("byId('soloButton').click(); document.querySelector('[data-modal=startSolo]').click();byId('saveFleet').click(); true")
                    self.wait_for(lambda: self.panel.solo is not None)
                    game = self.panel.solo
                    self.wait_for(lambda: self.js("Boolean(document.querySelector('[data-overlay=mulligan]'))"))
                    self.js("document.querySelector('[data-overlay=mulligan] .pick-cards button').click(); "
                            "document.querySelector('[data-modal=leave]').click(); true")
                    self.assertTrue(self.js("document.activeElement.dataset.modal==='stayInMatch'"))
                    self.js("window.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true})); true")
                    self.assertTrue(self.js("document.querySelector('[data-modal=confirmPick]').textContent.includes('更换 1 张')"))
                    self.assertEqual(game.revision, 0)

                    self.js("document.querySelector('[data-modal=keep]').click(); true")
                    self.wait_for(lambda: game.revision == 1)
                    game.apply(game.actor, game.bot_action())
                    self.panel.publish()
                    self.wait_for(lambda: self.js("document.getElementById('modal').hidden"))
                    self.js("document.getElementById('exitMatch').click(); "
                            "document.querySelector('[data-modal=stayInMatch]').click(); true")
                    self.wait_for(lambda: self.js("document.getElementById('modal').hidden"))
                    self.assertIs(self.panel.solo, game)
                    self.assertEqual(game.revision, 2)

                    self.js("document.getElementById('exitMatch').click(); "
                            "document.querySelector('[data-modal=confirmExit]').click(); true")
                    self.wait_for(lambda: self.panel.solo is None)
                    self.wait_for(lambda: self.js("!document.getElementById('home').hidden"))
                    self.assertTrue(self.js("document.getElementById('exitMatch').hidden"))
            finally:
                self.release_window()

    def test_shell_selection_previews_and_sends_only_the_selected_round(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None)
                self.wait_for(lambda: self.js("typeof renderSelection==='function' && !!bridge"))
                game = DuelGame(seed=31, first=0)
                for seat in (0, 1):
                    game.apply(seat, {'type':'mulligan', 'cards':[]})

                def ship(uid, key, lane):
                    spec = CATALOG[key]
                    return _Card(uid, spec, spec.hp, ready=True, lane=lane)

                own, enemy = game._players
                own.board[:] = [ship('yamato', 'dawn', 0), ship('colombo', 'ship_4179572464', 1),
                                ship('midway', 'ship_4179605488', 2)]
                enemy.board[:] = [ship('harugumo', 'foam', 0), ship('vermont', 'solstice', 1)]
                enemy.trap = _Card('hidden-smoke', CATALOG['smoke'], 0)
                enemy.reserve = 1
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.phase==='main' && byId('modal').hidden"))

                self.assertTrue(self.js("""
                    qUid('midway').click();
                    !byId('rightRail').querySelector('[data-shell-pick]') &&
                    !applicableTarget('vermont') && !applicableTarget('flagship')
                """))
                self.assertEqual(self.js("""
                    qUid('colombo').click();
                    Array.from(byId('rightRail').querySelectorAll('[data-shell-pick]'),b=>b.dataset.shellPick).join('/')
                """), 'AP/SAP')
                self.assertTrue(self.js("""
                    byId('rightRail').querySelector('[data-shell-pick=SAP]').click();
                    qUid('vermont').dispatchEvent(new PointerEvent('pointerover',{bubbles:true}));
                    const sap=view.attack_previews.colombo.vermont.shells.SAP;
                    applicableTarget('vermont').shell==='SAP' &&
                    byId('actionReadout').textContent.includes(armorZones[sap.armor_zone]) &&
                    byId('actionReadout').textContent.includes(shellEffects[sap.effect]) &&
                    byId('actionReadout').textContent.includes('起跳 '+sap.ricochet_start_deg+'°／必跳 '+sap.ricochet_always_deg+'°') &&
                    byId('actionReadout').textContent.includes('命中后跳弹 '+DuelTorpedoes.percent(sap.ricochet_chance)) &&
                    byId('actionReadout').textContent.includes('穿深 '+sap.penetration_mm+' mm') &&
                    qUid('vermont').classList.contains('aim-current') && !document.querySelector('#combatForecast,.combat-forecast')
                """))
                self.assertTrue(self.js("""
                    qUid('yamato').click();
                    qUid('vermont').dispatchEvent(new PointerEvent('pointerover',{bubbles:true}));
                    const ap=view.attack_previews.yamato.vermont.shells.AP;
                    document.activeElement.dataset.shellPick==='AP' &&
                    byId('actionReadout').textContent.includes(armorZones[ap.armor_zone]) &&
                    byId('actionReadout').textContent.includes('对手可能回应') &&
                    !byId('actionReadout').textContent.includes('雾幕转向')
                """))
                focused = json.loads(self.js("""
                    const ammo=byId('rightRail').querySelector('[data-shell-pick=HE]');
                    ammo.focus(); ammo.click();
                    const he=view.attack_previews.yamato.vermont.shells.HE;
                    const shellHasFocus=document.activeElement.dataset.shellPick==='HE' && document.activeElement.getAttribute('aria-pressed')==='true';
                    const target=qUid('vermont'); target.focus();
                    target.dispatchEvent(new FocusEvent('focusin',{bubbles:true}));
                    const text=byId('actionReadout').textContent;
                    JSON.stringify({shellHasFocus,targetHasFocus:document.activeElement===qUid('vermont'),
                      selectedShell:applicableTarget('vermont').shell,damage:text.includes('造成 '+he.damage),
                      retaliation:text.includes('还击 '+he.retaliation),fire:text.includes('可起火')===he.can_ignite,
                      noFloating:!document.querySelector('#combatForecast,.combat-forecast')})
                """))
                self.assertEqual(focused, dict(shellHasFocus=True, targetHasFocus=True, selectedShell='HE',
                                               damage=True, retaliation=True, fire=True, noFloating=True))
                self.assertTrue(self.js("""
                    qUid('vermont').dispatchEvent(new PointerEvent('pointerout',{bubbles:true,relatedTarget:byId('rightRail')}));
                    const kept=qUid('vermont').classList.contains('aim-current') && byId('actionReadout').classList.contains('target-readout');
                    const shellButton=byId('rightRail').querySelector('[data-shell-pick=HE]'); shellButton.focus();
                    qUid('vermont').dispatchEvent(new FocusEvent('focusout',{bubbles:true,relatedTarget:shellButton}));
                    kept && qUid('vermont').classList.contains('targetable') && !qUid('vermont').classList.contains('aim-current') &&
                    !byId('actionReadout').classList.contains('target-readout')
                """))
                self.assertTrue(self.js("""
                    byId('rightRail').querySelector('[data-cmd=inspect]').click();
                    const ammoReadout=activeDialog().querySelector('.shell-readout');
                    ammoReadout.textContent.includes('460 mm') && ammoReadout.textContent.includes('高爆弹')
                """))
                self.js("activeDialog().querySelector('[data-modal=dismissDetail]').click(); true")
                self.wait_for(lambda: self.js("byId('modal').hidden"))
                expected = game.view(0)['attack_previews']['yamato']['vermont']['shells']['HE']
                self.js("qUid('vermont').click(); true")
                self.wait_for(lambda: game.phase == 'reaction')
                self.assertEqual(game.history[-1][1], {'type':'attack', 'card':'yamato', 'target':'vermont', 'shell':'HE'})
                game.apply(1, {'type':'pass'})
                self.assertEqual((enemy.board[1].hp, enemy.board[1].burn_turns),
                                 (expected['target_hp'], int(expected['can_ignite'])))
                self.panel.publish()
                self.wait_for(lambda: self.js(f'view.revision==={game.revision}'))
                self.js("byId('logButton').click();true")
                self.wait_for(lambda: self.js("!!activeDialog()?.querySelector('.event-log')"))
                log = self.js("activeDialog().querySelector('.event-log').textContent")
                self.assertIn('HE 免跳弹', log)
                self.assertIn(f"穿深 {expected['penetration_mm']:g} mm", log)
            finally:
                self.release_window()

    def test_function_key_and_precision_spotter_use_distinct_equipment_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None)
                self.wait_for(lambda: self.js("typeof renderSelection==='function' && !!bridge"))
                game = DuelGame(seed=11, first=0)
                for seat in (0, 1):
                    game.apply(seat, {'type':'mulligan', 'cards':[]})
                self.panel.solo = game
                own, enemy = game._players

                def ship(uid, key, lane):
                    spec = CATALOG[key]
                    return _Card(uid, spec, spec.hp, ready=True, lane=lane)

                bungo = ship('bungo', 'ship_4074714832', 0)
                wisconsin = ship('wisconsin', 'ship_3529455600', 1)
                laffey = ship('laffey', 'ship_3550361584', 2)
                wisconsin.ready, wisconsin.attacked = False, True
                wisconsin.equipment.instruction_progress = wisconsin.equipment.instruction.maximum
                own.board[:] = [bungo, wisconsin, laffey]
                enemy.board[:] = [ship('shimakaze', 'dusk', 3)]
                own.energy = own.max_energy = 7
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.phase==='main' && byId('modal').hidden"))

                self.assertTrue(self.js("""
                    qUid('wisconsin').click();
                    const instruction=byId('rightRail').querySelector('[data-ability=combat_instruction]');
                    instruction.getAttribute('aria-keyshortcuts')==='F' &&
                    instruction.textContent.includes('立即系统装填') && instruction.textContent.includes('充能 3/3')
                """))
                revision = game.revision
                self.js("""
                    window.dispatchEvent(new KeyboardEvent('keydown',{key:'f',repeat:true}));
                    const field=document.createElement('textarea'); document.body.append(field); field.focus();
                    field.dispatchEvent(new KeyboardEvent('keydown',{key:'f',bubbles:true})); field.remove(); true
                """)
                self.assertEqual(game.revision, revision)
                self.js("window.dispatchEvent(new KeyboardEvent('keydown',{key:'f'})); true")
                self.wait_for(lambda: wisconsin.ready and game.revision > revision)
                self.assertEqual(game.history[-1][1], {'type':'ability', 'card':'wisconsin', 'ability':'combat_instruction'})
                self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))

                self.assertTrue(self.js("""
                    qUid('laffey').click();
                    const rail=byId('rightRail');
                    rail.querySelector('[data-ability=burst] kbd')?.textContent==='F' &&
                    rail.querySelector('[data-ability=timed_smoke]').textContent.includes('剩余 01:20 / 01:20')
                """))
                self.assertTrue(self.js("""
                    qUid('bungo').click();
                    const spotter=byId('rightRail').querySelector('[data-ability=precision_spotter]');
                    !spotter.disabled && !spotter.hasAttribute('aria-keyshortcuts') && spotter.textContent.includes('高精度侦察机')
                """))
                self.js("document.querySelector('[data-ability=precision_spotter]').click(); "
                        "document.querySelector('[data-cmd=ability]').click(); true")
                self.wait_for(lambda: bungo.equipment.precision_spotter)
                self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                self.assertTrue(self.js("""
                    qUid('bungo').click();
                    qUid('shimakaze').dispatchEvent(new PointerEvent('pointerover',{bubbles:true}));
                    byId('actionReadout').textContent.includes('侦察机校射') &&
                    !document.querySelector('#combatForecast,.combat-forecast')
                """))
            finally:
                self.release_window()

    def test_single_salvo_mode_uses_f_and_automatic_instruction_only_shows_charge(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None)
                self.wait_for(lambda: self.js("typeof renderSelection==='function' && !!bridge"))
                game = DuelGame(seed=13, first=0)
                for seat in (0, 1):
                    game.apply(seat, {'type':'mulligan', 'cards':[]})

                hawaii_spec = CATALOG['ship_3539908592']
                kleber_spec = CATALOG['ship_3435018064']
                hawaii = _Card('hawaii', hawaii_spec, hawaii_spec.hp, ready=True, lane=0)
                kleber = _Card('kleber-te', kleber_spec, kleber_spec.hp, ready=True, lane=1)
                kleber.equipment.instruction_progress = 2
                game._players[0].board[:] = [hawaii, kleber]
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.phase==='main' && byId('modal').hidden"))
                self.assertTrue(self.js("""
                    qUid('kleber-te').click();
                    const gauge=byId('rightRail').querySelector('[data-auto-ability=combat_instruction]');
                    gauge.tagName==='DIV' && gauge.textContent.includes('自动触发 · 充能 2/3') &&
                    gauge.querySelector('[role=meter]').getAttribute('aria-valuenow')==='2' &&
                    !gauge.querySelector('kbd') && !byId('rightRail').querySelector('button[data-ability=combat_instruction]')
                """))
                revision = game.revision
                self.js("window.dispatchEvent(new KeyboardEvent('keydown',{key:'f'})); true")
                self.wait_for(lambda: self.js("modal==='detail'"))
                self.assertEqual(game.revision, revision)
                self.js("activeDialog().querySelector('[data-modal=dismissDetail]').click(); true")
                self.wait_for(lambda: self.js("byId('modal').hidden"))
                self.assertTrue(self.js("""
                    qUid('hawaii').click();
                    const control=byId('rightRail').querySelector('[data-ability=weapon_mode]');
                    control.getAttribute('aria-keyshortcuts')==='F' && control.textContent.includes('普通弹模式')
                """))
                self.js("window.dispatchEvent(new KeyboardEvent('keydown',{key:'f'})); true")
                self.wait_for(lambda: hawaii.equipment.alternate_mode)
                self.assertEqual(game.history[-1][1], {'type':'ability', 'card':'hawaii', 'ability':'weapon_mode'})
                self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                self.assertTrue(self.js("""
                    qUid('hawaii').click();
                    byId('rightRail').querySelector('[data-mode-active=true]').textContent.includes('改进弹模式')
                """))
            finally:
                self.release_window()

    def test_timed_gear_retains_selection_and_free_withdrawal_shows_native_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None)
                self.wait_for(lambda: self.js("typeof renderSelection==='function' && !!bridge"))
                game = DuelGame(seed=19, first=0, battle_mode='conquest', account_powers=(97_156, None))
                for seat in (0, 1):
                    game.apply(seat, {'type':'mulligan', 'cards':[]})

                def ship(uid, key, lane):
                    spec = CATALOG[key]
                    return _Card(uid, spec, spec.hp, ready=True, lane=lane)

                laffey = ship('laffey', 'ship_3550361584', 0)
                sibir = ship('sibir', 'ship_3550426576', 1)
                thor = ship('thor', 'ship_4284429616', 2)
                thor.equipment.timed_remaining['timed_boost'] = 15
                fast_ship = ship('fast-ship', 'ship_3760076208', 3)
                own = game._players[0]
                own.board[:] = [laffey, sibir, thor, fast_ship]
                own.energy = own.max_energy = 9
                damage_ship(sibir, 2, 'ordinary')
                damage_ship(sibir, 1, 'citadel')
                damage_ship(sibir, 1, 'dot')
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.phase==='main' && byId('modal').hidden"))
                self.assertTrue(self.js("""
                    byId('playerHUD').querySelectorAll('.flag-command-pips i.filled').length===9 &&
                    byId('playerHUD').querySelectorAll('.flag-command-pips i').length===13 &&
                    byId('opponentHUD').querySelectorAll('.flag-command-pips i').length===12 &&
                    byId('turnSignal').textContent.includes('我方整备')
                """))
                self.js("qUid('sibir').click(); byId('rightRail').querySelector('[data-cmd=inspect]').click(); true")
                self.assertTrue(self.js("""
                    const recovery=activeDialog().querySelector('.recovery-readout');
                    recovery.textContent.includes('可恢复耐久') && recovery.textContent.includes('20 秒维修上限') &&
                    recovery.querySelectorAll('.recovery-breakdown dd').length===3
                """))
                self.js("activeDialog().querySelector('[data-modal=dismissDetail]').click(); true")
                self.wait_for(lambda: self.js("byId('modal').hidden"))

                self.js("qUid('laffey').click(); document.querySelector('[data-ability=timed_smoke]').click(); true")
                self.wait_for(lambda: self.js("selected==='laffey' && document.querySelector('[data-ability=timed_smoke]')?.getAttribute('aria-pressed')==='true'"))
                self.assertTrue(self.js("document.querySelector('[data-ability=timed_smoke] [role=meter]').getAttribute('aria-valuetext')==='01:20 / 01:20'"))
                self.assertTrue(self.js("""
                    const smoke=byId('rightRail').querySelector('[data-ability=timed_smoke]');
                    smoke.disabled && smoke.textContent.includes('首回合锁定') && !smoke.querySelector('.timed-switch-label') &&
                    byId('rightRail').querySelector('.timed-gear-hint').textContent.includes('下次己方整备')
                """))
                revision=game.revision
                self.js("document.querySelector('[data-ability=timed_smoke]').click();true")
                self.assertEqual(game.revision, revision)
                self.js("qUid('thor').click(); byId('rightRail').querySelector('[data-ability=timed_boost]').click();true")
                self.wait_for(lambda:self.js("selected==='thor' && byId('rightRail').querySelector('[data-ability=timed_boost]').disabled"))

                self.assertTrue(self.js("qUid('fast-ship').click(); document.querySelector('[data-cmd=withdrawSelected]').textContent.includes('免费')"))
                energy = own.energy
                self.js("document.querySelector('[data-cmd=withdrawSelected]').click(); true")
                self.wait_for(lambda: fast_ship in own.hand)
                self.assertEqual(own.energy, energy)
                game.apply(0, {'type':'reposition', 'card':'laffey', 'lane':3})
                self.panel.publish()
                self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                self.assertTrue(self.js("""
                    qUid('laffey').click();
                    const toggle=document.querySelector('[data-ability=timed_smoke]');
                    toggle.disabled && toggle.textContent.includes('剩余 01:00 / 01:20') &&
                    byId('turnSignal').textContent.includes('我方回合')
                """))
                self.assertTrue(self.js("""
                    qUid('thor').click();
                    const boost=byId('rightRail').querySelector('[data-ability=timed_boost]');
                    boost.disabled && boost.textContent.includes('生效中') &&
                    boost.querySelector('[role=meter]').getAttribute('aria-valuenow')==='0'
                """))
                game.apply(0, {'type':'end'})
                game.apply(1, {'type':'end'})
                self.panel.publish()
                self.wait_for(lambda:self.js(f"view.revision==={game.revision}"))
                self.js("qUid('laffey').click();true")
                self.assertTrue(self.js("byId('rightRail').querySelector('[data-ability=timed_smoke] .timed-switch-label').textContent==='关闭'"))
                self.js("byId('rightRail').querySelector('[data-ability=timed_smoke]').click();true")
                self.wait_for(lambda:self.js("selected==='laffey' && byId('rightRail').querySelector('[data-ability=timed_smoke]')?.getAttribute('aria-pressed')==='false'"))
                self.assertEqual(laffey.equipment.timed_remaining['timed_smoke'],60)
            finally:
                self.release_window()

    def test_chart_clock_advances_only_on_completed_turns_and_reports_timed_results(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None)
                self.wait_for(lambda: self.js("typeof renderSelection==='function' && !!bridge"))
                game = DuelGame(seed=11, first=0, battle_mode='conquest', config=DuelMatchConfig(turn_seconds=45))
                for seat in (0, 1):
                    game.apply(seat, {'type':'mulligan', 'cards':[]})
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.phase==='main' && !!byId('turnClock')"))
                self.assertTrue(self.js("""
                    byId('chartHud').querySelector('.chart-countdown b').textContent==='20:00' &&
                    byId('turnClock').parentElement.querySelector('small').textContent==='操作限时'
                """))
                self.js("window.wallBefore=byId('turnClock').textContent; byId('chartHud').click(); true")
                self.wait_for(lambda: self.js("modal==='chart' && byId('turnClock').textContent!==wallBefore"))
                self.assertTrue(self.js("""
                    activeDialog().querySelector('.chart-countdown').textContent.includes('每结束一回合推进 00:20') &&
                    activeDialog().querySelector('.chart-countdown b').textContent==='20:00'
                """))
                game.apply(0, {'type':'end'})
                self.panel.publish()
                self.wait_for(lambda: self.js("activeDialog()?.querySelector('.chart-countdown b')?.textContent==='19:40'"))
                while game.conquest.remaining_seconds > 20:
                    game.apply(game.actor, {'type':'end'})
                game.conquest.score[0] += 1
                game.apply(game.actor, {'type':'end'})
                self.panel.publish()
                self.wait_for(lambda: self.js("modal==='finish' && !!activeDialog().querySelector('.report-titles p')"))
                self.assertEqual(self.js("activeDialog().querySelector('.report-titles p').textContent"),
                                 '海图时间耗尽 · 我方比分领先')
                self.assertEqual(self.js("byId('chartHud').querySelector('.chart-countdown b').textContent"), '00:00')

                tied = DuelGame(seed=33, first=0, battle_mode='conquest', config={'hp_percent': 200})
                for seat in (0, 1):
                    tied.apply(seat, {'type':'mulligan', 'cards':[]})
                self.panel.solo = tied
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.phase==='main' && byId('chartHud').querySelector('.chart-countdown b').textContent==='20:00'"))
                while tied.phase != 'finished':
                    tied.apply(tied.actor, {'type':'end'})
                self.panel.publish()
                self.wait_for(lambda: self.js("activeDialog()?.querySelector('.report-titles p')?.textContent==='海图时间耗尽 · 双方比分相同'"))
            finally:
                self.release_window()

    def test_room_and_storage_notices_are_dismissible_without_routine_popups(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win=MainWindow(directory)
            self.panel=self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda:self.panel.web is not None and self.js("!!bridge && modal==='fleet'"))
                self.panel.publish('演习偏好保存失败',notice_kind='storage')
                self.wait_for(lambda:self.js("!!activeDialog().querySelector('#bridgeNotice:not([hidden])')"))
                self.assertEqual(self.js("byId('bridgeNotice').querySelector('strong').textContent"),'本地资料读写失败')
                self.js("byId('bridgeNotice').querySelector('button').click();true")
                self.panel.publish('演习偏好保存失败',notice_kind='storage')
                self.assertTrue(self.js("byId('bridgeNotice').hidden"))
                self.assertTrue(self.js("""(()=>{
                  closeDialog(true);
                  DuelNotices.sync({room_status:'reconnecting',reconnect_message:'正在重新连接原席位'});
                  const notice=byId('bridgeNotice'),shown=!notice.hidden&&notice.textContent.includes('原席位');
                  DuelNotices.sync({room_status:'playing'});
                  DuelNotices.sync({notice_kind:'lesson',message:'请按当前教学步骤操作'});
                  return shown&&notice.hidden&&!byId('hint');
                })()"""))
            finally:
                self.release_window()

    def test_command_shortage_marks_own_counter_and_keeps_free_reactions_playable(self):
        from test_duel_equipment import battlefield
        from test_duel_engine import card_to
        game, blue, _ = battlefield(('reef',), ('daring',))
        player = game._players[0]
        player.energy = 0
        hull = next(c for c in player.deck + player.hand if c.spec.kind == 'ship')
        if hull in player.deck:
            player.deck.remove(hull)
            player.hand.append(hull)
        reaction = card_to(game, 0, 'smoke')
        scout = blue['reef']
        pending = game.view(0)['command_shortfalls']
        self.assertEqual(pending[hull.uid]['play'], hull.command_cost)
        self.assertEqual(pending[scout.uid]['radar'], 1)
        self.assertNotIn(reaction.uid, pending)
        self.assertEqual(game.view(1)['command_shortfalls'], {})
        self.assertEqual(game.view(None)['command_shortfalls'], {})
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None and self.js("!!window.DuelUI"))
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.phase==='main' && !modal && !overlayClosing"))
                self.js(f"qUid({json.dumps(hull.uid)}).click(); true")
                alert = "!!byId('playerHUD').querySelector('.flag-command.command-short')"
                self.assertTrue(self.js(alert))
                self.assertFalse(self.js("!byId('bridgeNotice').hidden || !!byId('hint')"))
                self.assertFalse(self.js("!!byId('opponentHUD').querySelector('.command-short')"))
                self.js(f"qUid({json.dumps(scout.uid)}).click(); true")
                self.wait_for(lambda: not self.js(alert))
                revision = game.revision
                self.js("byId('rightRail').querySelector('[data-ability=radar]').click(); true")
                self.assertTrue(self.js(alert))
                self.assertFalse(self.js("!byId('bridgeNotice').hidden || !!byId('hint')"))
                self.assertEqual(game.revision, revision)
                self.js(f"qUid({json.dumps(reaction.uid)}).click(); byId('rightRail').querySelector('[data-cmd=set]').click(); true")
                self.wait_for(lambda: player.trap is reaction)
            finally:
                self.release_window()

    def test_chart_dispatches_selected_hull_without_exposing_its_order(self):
        import random
        from test_duel_equipment import battlefield
        from wows_training.duel_conquest import ConquestGame, Passage
        game, blue, _ = battlefield(('dusk', 'reef', 'dawn'), ('dawn',))
        game.conquest = ConquestGame(random.Random(3))
        first, second = game.conquest.points[:2]
        game.conquest.passages[0][blue['reef'].uid] = Passage(first['u'], first['v'], first['name'], arrived=True)
        game.conquest.passages[0][blue['dawn'].uid] = Passage(.5, .8, second['name'])
        blue['dusk'].contest_bonus = True
        site = game.conquest.points[-1]['name']
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None and self.js("!!window.DuelUI"))
                with patch.object(self.panel, '_schedule_bot'):
                    self.panel.solo = game
                    self.panel.publish()
                    self.wait_for(lambda: self.js("view?.phase==='main' && !modal && !overlayClosing"))
                    self.js("byId('chartHud').click(); true")
                    self.wait_for(lambda: self.js("modal==='chart' && !!activeDialog().querySelector('[data-chart-dispatch]')"))
                    self.js(f"activeDialog().querySelector('[data-chart-dispatch={site}]').click(); true")
                    self.wait_for(lambda: self.js(f"intent==='contest' && dispatchPoint==='{site}' && !modal"))
                    self.assertTrue(self.js(f"document.querySelector('[data-dispatch-point={site}]').getAttribute('aria-pressed')==='true'"))
                    self.assertIn('结束本回合', self.js("byId('actionReadout').textContent"))
                    chart = game.view(0)['conquest']
                    button = "byId('rightRail').querySelector('[data-contest-ship]')"
                    self.assertEqual(self.js(f"{button}.querySelector('.dispatch-hull img').getAttribute('src')"), 'hulls/dusk.webp')
                    self.assertIn('驱逐舰', self.js(f"{button}.querySelector('.dispatch-identity').textContent"))
                    eta = chart['dispatch_eta'][blue['dusk'].uid][site]
                    weight = chart['points'][-1]['weight_by_class']['DD'] + 1
                    self.assertEqual(self.js(f"{button}.querySelector('.dispatch-measures').textContent"),
                                     f'预计 {eta} 航段争点权重 {weight}')
                    identities = self.js("document.querySelector('.dispatch-roster').textContent")
                    self.assertIn(f"驻守 {first['name']} 点", identities)
                    self.assertIn(f"原航向 {second['name']} 点", identities)
                    self.js(f"document.querySelector('[data-dispatch-point={first['name']}]').click(); true")
                    self.assertIn('得梅因 · 已驻守', self.js("document.querySelector('.dispatch-assigned').textContent"))
                    self.assertFalse(self.js(f"!!document.querySelector('[data-contest-ship=\"{blue['reef'].uid}\"]')"))
                    self.js(f"document.querySelector('[data-dispatch-point={site}]').click(); true")
                    self.js("byId('rightRail').querySelector('[data-contest-ship]').click(); true")
                    self.wait_for(lambda: game.actor == 1)
                    self.assertEqual(game.view(0)['conquest']['pending_order'],dict(uid=blue['dusk'].uid,point=site))
                    self.assertIsNone(game.view(1)['conquest']['pending_order'])
                    game.apply(1, dict(type='end'))
                    self.panel.publish()
                    self.wait_for(lambda: self.js("!!document.querySelector('#chartHud .chart-contact.friendly img')"))
                    self.js("byId('chartHud').click(); true")
                    self.assertIn('岛风',self.js("activeDialog().querySelector('.chart-routes').textContent"))
                    self.js("closeDialog(true); byId('rightRail').querySelector('[data-cmd=contest]').focus(); true")
                    proxy = self.panel.web.focusProxy() or self.panel.web
                    QTest.keyClick(proxy, Qt.Key.Key_Return)
                    self.wait_for(lambda: self.js("document.activeElement.matches('[data-dispatch-point]')"))
                    QTest.keyClick(proxy, Qt.Key.Key_Return)
                    self.wait_for(lambda: self.js("document.activeElement.matches('[data-contest-ship]')"))
                    QTest.keyClick(proxy, Qt.Key.Key_Return)
                    self.wait_for(lambda: game.actor == 1)
            finally:
                self.release_window()

    def test_weapon_controls_follow_reload_and_mask_the_opponents_torpedoes(self):
        from test_duel_equipment import battlefield
        game, blue, red = battlefield(('dusk',), ('foam',))
        launcher = blue['dusk']
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None and self.js("!!catalogIndex.get('dusk')"))
                catalog_gear = self.js("cardFacts(catalogIndex.get('dusk'))")
                self.assertIn('可反复使用', catalog_gear)
                self.assertIn('管齐射', catalog_gear)
                self.assertNotIn('限用 1 次', catalog_gear)
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.phase==='main' && !modal && !overlayClosing"))
                select = f"if(selected!=={json.dumps(launcher.uid)})qUid({json.dumps(launcher.uid)}).click(); true"
                self.js(select)
                weapon = "byId('rightRail').querySelector('[data-ability=torpedo]')"
                self.assertFalse(self.js(f"{weapon}.disabled"))
                self.assertIn('装填完成', self.js(f"{weapon}.textContent"))
                self.assertIn('剩余', self.js("byId('rightRail').querySelector('[data-ability=smoke]').textContent"))
                self.js(f"{weapon}.click(); true")
                sight = self.js("document.querySelector('.torpedo-aim-brief').textContent")
                self.assertIn('20 km · 可预判 1、2、3、4 号位', sight)
                self.assertIn('62 节 · 敌方第 2 个回合末抵达', sight)
                self.assertIn('可命中全部舰种', sight)
                self.js("document.querySelector('[data-torpedo-lane]').click(); "
                        "byId('rightRail').querySelector('[data-cmd=fireTorpedoes]').click(); true")
                self.wait_for(lambda: launcher.equipment.cooldowns['torpedo'] > 0)
                turns = launcher.equipment.cooldowns['torpedo']
                self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                self.js(select)
                self.assertTrue(self.js(f"{weapon}.disabled"))
                status = self.js(f"{weapon}.textContent")
                self.assertIn(f'装填还需 {turns} 个行动回合', status)
                self.assertNotIn('剩余', status)
                self.assertNotIn('未公开', status)

                enemy_uid = json.dumps(red['foam'].uid)
                self.js(f"qUid({enemy_uid}).dispatchEvent(new MouseEvent('contextmenu',{{bubbles:true}})); true")
                self.wait_for(lambda: self.js("modal==='detail'"))
                enemy_gear = self.js("""[...activeDialog().querySelectorAll('.ability-fact b')]
                    .filter(row=>row.textContent.startsWith('鱼雷')).map(row=>row.textContent).join(' / ')""")
                self.assertIn('装填状态未公开', enemy_gear)
                self.assertIn('使用状态未公开', enemy_gear)
                self.assertNotIn('装填完成', enemy_gear)
                self.assertNotIn('装填还需', enemy_gear)
                self.assertNotIn('管齐射', enemy_gear)
                self.js("activeDialog().querySelector('[data-modal=dismissDetail]').click(); true")
                while launcher.equipment.cooldowns['torpedo'] or game.actor != 0:
                    game.apply(game.actor, dict(type='end'))
                self.panel.publish()
                self.wait_for(lambda: self.js(f"view.revision==={game.revision} && !modal && !overlayClosing"))
                self.js(select)
                self.assertFalse(self.js(f"{weapon}.disabled"))
                self.assertIn('装填完成', self.js(f"{weapon}.textContent"))
            finally:
                self.release_window()

    def test_kitakami_switches_shared_launchers_from_gear_and_its_live_dossier(self):
        import random
        from test_duel_equipment import battlefield
        from wows_training.duel_conquest import ConquestGame
        key = 'ship_3655251664'
        game, blue, _ = battlefield((key,), ('tide', 'dawn'))
        game.conquest = ConquestGame(random.Random(3))
        uid = json.dumps(blue[key].uid)
        weapon = "byId('rightRail').querySelector('[data-ability=torpedo]')"
        switch = "byId('rightRail').querySelector('[data-torpedo-switch]')"
        details = "activeDialog().querySelector('[data-torpedo-detail]')"
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI"))
                with patch.object(self.panel, '_schedule_bot'):
                    self.panel.solo = game
                    self.panel.publish()
                    self.wait_for(lambda: self.js("view?.phase==='main' && !modal && !overlayClosing"))
                    archive = self.js(f"cardFacts(catalogIndex.get('{key}'))")
                    self.assertIn('最远跨 3 位', archive)
                    self.assertIn('战列舰、航空母舰', archive)
                    self.assertNotIn('data-torpedo-switch', archive)
                    old_ship = self.js("cardFacts(catalogIndex.get('ship_4280202960'))")
                    self.assertNotIn('data-ammo-index="1"', old_ship)
                    self.js(f"qUid({uid}).click(); {weapon}.click(); true")
                    self.assertEqual(self.js("document.querySelectorAll('[data-torpedo-lane]').length"), 2)
                    self.assertIn('12 km · 可预判 1、2 号位', self.js("document.querySelector('.torpedo-aim-brief').textContent"))
                    self.js(f"document.querySelector('[data-cmd=cancel]').click(); qUid({uid}).click(); {switch}.click(); true")
                    self.wait_for(lambda: self.js(f"selected==={uid} && {weapon}?.textContent.includes('换弹还需 1 个行动回合')"))
                    self.assertTrue(self.js(f"{weapon}.disabled && {switch}.disabled"))
                    self.assertEqual(game.history[-1][1]['ability'], 'torpedo_switch')
                    game.apply(0, dict(type='end'))
                    game.apply(1, dict(type='end'))
                    self.panel.publish()
                    self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                    self.js(f"qUid({uid}).click(); {weapon}.click(); true")
                    self.assertIn('20 km · 可预判 1、2、3、4 号位', self.js("document.querySelector('.torpedo-aim-brief').textContent"))
                    self.assertIn('67 节 · 敌方第 2 个回合末抵达', self.js("document.querySelector('.torpedo-aim-brief').textContent"))
                    hidden_lane = "document.querySelector('[data-torpedo-lane=\"0\"]')"
                    self.assertIn('未发现', self.js(f"{hidden_lane}.getAttribute('aria-label')"))
                    self.assertNotIn('免疫', self.js(f"{hidden_lane}.getAttribute('aria-label')"))
                    self.js(f"{hidden_lane}.click(); document.querySelector('[data-torpedo-lane=\"3\"]').click(); "
                            "document.querySelector('[data-cmd=fireTorpedoes]').click(); true")
                    self.wait_for(lambda: self.js("byId('torpedoTrack').textContent.includes('深水鱼雷')"))
                    self.assertIn('67 节', self.js("byId('torpedoTrack').textContent"))
                    self.js(f"qUid({uid}).dispatchEvent(new MouseEvent('contextmenu',{{bubbles:true}}));true")
                    self.wait_for(lambda: self.js("modal==='detail'"))
                    self.assertIn('当前舷就绪 3 / 5 座', self.js(f"{details}.textContent"))
                    self.assertIn('下一座还需 81 秒', self.js(f"{details}.textContent"))
                    self.assertIn('5 秒 / 1 个行动回合', self.js(f"{details}.textContent"))
                    self.js(f"{details}.querySelector('[data-torpedo-switch]').click(); true")
                    self.wait_for(lambda: self.js(f"{details}.querySelector('[data-ammo-index=\"0\"] .torpedo-loaded')?.textContent==='现装'"))
                    self.assertIn('换弹还需 1 个行动回合', self.js(f"{details}.textContent"))
                    self.assertIn('深水鱼雷', self.js("byId('torpedoTrack').textContent"))
            finally:
                self.release_window()

    def test_fixed_smoke_marks_its_chart_position_and_empty_berth_after_departure(self):
        import random
        from test_duel_equipment import battlefield
        from wows_training.duel_conquest import ConquestGame, Passage
        game, blue, red = battlefield(('tide', 'dusk'), ('dusk',))
        game.conquest = ConquestGame(random.Random(3))
        point = game.conquest.points[0]
        patrol, home = blue['dusk'], blue['tide']
        game.conquest.passages[0][patrol.uid] = Passage(point['u'], point['v'], point['name'], arrived=True)
        game.apply(0, dict(type='ability', ability='smoke', card=patrol.uid, target=patrol.uid))
        game.smoke.emit(game, 1, red['dusk'], 'smoke')
        uid = json.dumps(home.uid)
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI"))
                with patch.object(self.panel, '_schedule_bot'):
                    self.panel.solo = game
                    self.panel.publish()
                    self.wait_for(lambda: self.js("view?.phase==='main' && !modal && !overlayClosing"))
                    self.js(f"qUid({uid}).click(); document.querySelector('[data-ability=smoke]').click(); qUid({uid}).click(); true")
                    self.wait_for(lambda: self.js("view?.smoke_zones?.length===2"))
                    self.assertTrue(self.js("!!byId('chartHud').querySelector('.map-smoke')"))
                    self.assertFalse(self.js("!!byId('enemyRow').querySelector('.slot-smoke')"))
                    self.assertTrue(self.js("""[...byId('allyRow').querySelectorAll('.slot-smoke')].every(
                        label=>getComputedStyle(label).pointerEvents==='none')"""))
                    self.js("byId('chartHud').click();true")
                    self.wait_for(lambda: self.js("!!activeDialog()?.querySelector('.chart-smoke-list')"))
                    chart = self.js("activeDialog().querySelector('.chart-smoke-list').innerText")
                    self.assertIn('1 号位', chart)
                    self.assertNotIn('敌方', chart)
                    self.assertIn('固定烟区', chart)
                    self.js("closeDialog(true); true")
                    game.apply(0, dict(type='reposition', card=home.uid, lane=3))
                    self.panel.publish()
                    self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                    self.assertTrue(self.js("!!byId('allyRow').querySelector('.slot.empty[data-slot=\"0\"] .slot-smoke')"))
                    self.assertFalse(self.js("!!byId('allyRow').querySelector('[data-slot=\"3\"] .slot-smoke')"))
                    clock = self.js("byId('chartSmokeReadout').textContent")
                    game.apply(0, dict(type='end'))
                    self.panel.publish()
                    self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                    self.assertNotEqual(self.js("byId('chartSmokeReadout')?.textContent"), clock)
            finally:
                self.release_window()

    def test_frontline_cloud_stays_on_its_berth_for_the_next_ship(self):
        from test_duel_sectors import berth, game
        table = game()
        emitter = berth(table, 0, 'tide', 'A', 0)
        relief = berth(table, 0, 'dawn', 'A', 2)
        unknown = berth(table, 1, 'dusk', 'C', 1)
        table.smoke.emit(table, 1, unknown, 'smoke')
        with tempfile.TemporaryDirectory() as directory, patch.object(DuelPanel, '_schedule_bot'):
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI"))
                self.panel.solo = table
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.sector_battle && !modal && !overlayClosing"))
                self.js(f"DuelSectors.choose('A');qUid({json.dumps(emitter.uid)}).click();byId('rightRail').querySelector('[data-ability=smoke]').click();qUid({json.dumps(emitter.uid)}).click();true")
                self.wait_for(lambda: self.js("view.smoke_zones.some(z=>z.sector==='A' && z.lane===0)"))
                self.assertTrue(self.js("view.smoke_zones.every(z=>z.seat===seat)"))
                position = "byId('allyRow').querySelector('[data-slot=\"0\"]')"
                self.assertIn('固定烟区', self.js(f"{position}.querySelector('.slot-smoke').textContent"))
                table.apply(0, dict(type='reposition', card=emitter.uid, lane=1))
                self.panel.publish()
                self.wait_for(lambda: self.js(f"view.revision==={table.revision}"))
                self.assertTrue(self.js(f"""
                    {position}.classList.contains('empty') &&
                    getComputedStyle({position}.querySelector('.berth-smoke-cloud')).pointerEvents==='none' &&
                    !byId('allyRow').querySelector('[data-slot="1"] .slot-smoke')
                """))
                self.js("DuelSectors.choose('C');true")
                self.assertFalse(self.js("!!byId('battle').querySelector('.slot-smoke')"))
                self.assertNotIn(unknown.spec.name, self.js("byId('enemyRow').textContent"))
                self.js("byId('chartHud').click();true")
                self.wait_for(lambda:self.js("!!activeDialog()?.querySelector('.chart-smoke-list')"))
                listing=self.js("activeDialog().querySelector('.chart-smoke-list').textContent")
                self.assertIn('我方 · A 点 · 1 号位', listing)
                self.assertNotIn('敌方', listing)
                self.js("closeDialog(true);DuelSectors.choose('A');true")
                table.apply(0, dict(type='end'))
                table.apply(1, dict(type='end'))
                table.apply(0, dict(type='reposition', card=relief.uid, lane=0))
                self.panel.publish()
                self.wait_for(lambda: self.js(f"view.revision==={table.revision}"))
                self.assertTrue(self.js(f"""
                    {position}.querySelector('[data-uid="{relief.uid}"]') &&
                    {position}.querySelector('.slot-smoke') && cardByUid('{relief.uid}').smoke_cover.screened
                """))
            finally:
                self.release_window()

    def test_known_enemy_smoke_stays_visible_without_identifying_the_ship(self):
        from test_duel_equipment import ability, next_side
        from test_duel_sectors import berth, game
        from wows_training.duel_engine import TRAINING_SHIPS

        table = game(tuple(dict.fromkeys(('tide', 'estuary', 'reef', *TRAINING_SHIPS)))[:10])
        fixed = berth(table, 1, 'tide', 'A', 0)
        mobile = berth(table, 1, 'estuary', 'A', 1)
        berth(table, 0, 'reef', 'A', 0)
        berth(table, 0, 'tide', 'A', 1)
        next_side(table)
        with tempfile.TemporaryDirectory() as directory, patch.object(DuelPanel, '_schedule_bot'):
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js('!!window.DuelUI'))
                self.panel.solo = table
                self.panel.publish()
                self.wait_for(lambda: self.js('view?.sector_battle && !modal && !overlayClosing'))
                self.js("DuelSectors.choose('A');true")
                self.assertTrue(self.js(f"!!qUid('{fixed.uid}') && !!qUid('{mobile.uid}')"))
                ability(table, fixed, 'smoke', fixed)
                ability(table, mobile, 'fuel_smoke')
                self.panel.publish()
                self.wait_for(lambda: self.js(f'view.revision==={table.revision}'))
                self.assertFalse(self.js(f"!!qUid('{fixed.uid}') || !!qUid('{mobile.uid}')"))
                fixed_slot = "byId('enemyRow').querySelector('[data-slot=\"0\"]')"
                last_slot = "byId('enemyRow').querySelector('[data-slot=\"1\"]')"
                mobile_map = "byId('chartHud').querySelector('.map-smoke[data-last-seen]')"
                self.assertTrue(self.js(f"{fixed_slot}.classList.contains('empty') && "
                                        f"!!{fixed_slot}.querySelector('.berth-smoke-cloud')"))
                self.assertIn('末次观测', self.js(f"{last_slot}.querySelector('.slot-smoke').textContent"))
                map_pos = self.js(f"[{mobile_map}.style.left,{mobile_map}.style.top]")
                table.apply(1, dict(type='reposition', card=mobile.uid, lane=2))
                self.panel.publish()
                self.wait_for(lambda: self.js(f'view.revision==={table.revision}'))
                self.assertEqual(self.js(f"[{mobile_map}.style.left,{mobile_map}.style.top]"), map_pos)
                self.assertTrue(self.js(f"!!{last_slot}.querySelector('.berth-smoke-cloud[data-last-seen]')"))
                self.assertFalse(self.js("!!byId('enemyRow').querySelector('[data-slot=\"2\"] .slot-smoke')"))
                self.js("DuelSectors.choose('B');true")
                self.assertFalse(self.js("!!byId('enemyRow').querySelector('.berth-smoke-cloud')"))
                self.js("DuelSectors.choose('A');true")
                self.assertTrue(self.js(f"!!{fixed_slot}.querySelector('.berth-smoke-cloud')"))
            finally:
                self.release_window()

    def test_reserve_free_deployment_and_paid_voyages_at_the_table(self):
        from test_duel_sectors import game as sector_game
        game = sector_game()
        player = game._players[0]
        ship = next(c for c in player.hand if c.spec.kind == 'ship')
        player.energy = 0
        with tempfile.TemporaryDirectory() as directory, patch.object(DuelPanel, '_schedule_bot'):
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI"))
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.sector_battle && !modal"))
                click_ship = f"qUid({json.dumps(ship.uid)}).click();true"
                self.js(click_ship)
                self.assertIn('免费', self.js("document.querySelector('[data-cmd=play]').textContent"))
                self.js("document.querySelector('[data-cmd=play]').click();true")
                self.wait_for(lambda: self.js("my().board.some(c=>c.in_reserve)"))
                self.assertEqual(player.energy, 0)
                self.assertEqual(game.view(1)['players'][0]['board'], [dict(hidden=True)])
                self.js(click_ship)
                self.js("document.querySelector('[data-cmd=sailShip]').click();true")
                self.js("document.querySelector('[data-dispatch-point=B]').click();true")
                order = "byId('rightRail').querySelector('[data-contest-ship]')"
                self.assertEqual(self.js(f"{order}.getAttribute('aria-disabled')"), 'true')
                self.assertIn(f'{ship.command_cost} 指挥', self.js(f"{order}.textContent"))
                revision = game.revision
                self.js(f"{order}.click();true")
                self.assertTrue(self.js("!!byId('playerHUD').querySelector('.command-short')"))
                self.assertEqual(game.revision, revision)
                game.apply(0, dict(type='end'))
                game.apply(1, dict(type='end'))
                self.panel.publish()
                self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                self.js(click_ship)
                self.js("document.querySelector('[data-cmd=sailShip]').click();document.querySelector('[data-dispatch-point=B]').click();true")
                self.js(f"{order}.click();true")
                self.wait_for(lambda: game.actor == 1)
                self.assertEqual(game.history[-1][1], dict(type='end', contest=ship.uid, point='B'))
                while game.actor != 0 or not game.conquest.passages[0][ship.uid].arrived:
                    game.apply(game.actor, dict(type='end'))
                self.panel.publish()
                self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                self.js("DuelSectors.choose('B');true")
                self.js(click_ship)
                self.assertFalse(self.js("!!document.querySelector('[data-cmd=withdrawSelected]')"))
                self.js("document.querySelector('[data-cmd=returnHome]').click();true")
                self.wait_for(lambda: game.actor == 1)
                self.assertEqual(game.history[-1][1], dict(type='end', contest=ship.uid, point='home'))
            finally:
                self.release_window()

    def test_frontline_transfer_prices_refresh_after_engine_boost(self):
        from test_duel_sectors import berth, game as sector_game
        game = sector_game()
        slow = berth(game, 0, 'solstice', 'A', 0)
        cruiser = berth(game, 0, 'cape', 'A', 1)
        fast = berth(game, 0, 'wake', 'A', 2)
        player = game._players[0]
        player.energy = 1
        with tempfile.TemporaryDirectory() as directory, patch.object(DuelPanel, '_schedule_bot'):
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI"))
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.sector_battle && !modal"))
                self.js("DuelSectors.choose('A');true")
                dispatch = """byId('rightRail').querySelector('[data-cmd=contest]').click();
                    byId('rightRail').querySelector('[data-dispatch-point=B]').click();true"""
                self.js(dispatch)
                def row(ship):
                    return f"""byId('rightRail').querySelector('[data-contest-ship="{ship.uid}"]')"""
                for ship, price in ((slow, '2 指挥'), (cruiser, '1 指挥'), (fast, '免费')):
                    self.assertIn(price, self.js(f"{row(ship)}.querySelector('.dispatch-measures').textContent"))
                self.assertEqual(self.js(f"{row(slow)}.getAttribute('aria-disabled')"), 'true')
                revision = game.revision
                self.js(f"{row(slow)}.click();true")
                self.assertTrue(self.js("!!byId('playerHUD').querySelector('.command-short')"))
                self.assertEqual(game.revision, revision)

                self.js(f"""byId('rightRail').querySelector('[data-cmd=cancel]').click();
                    qUid({json.dumps(cruiser.uid)}).click();
                    byId('rightRail').querySelector('[data-ability=engine_boost]').click();
                    byId('rightRail').querySelector('[data-cmd=ability]').click();true""")
                self.wait_for(lambda: cruiser.equipment.sprinted and self.js("my().energy===0 && !locked"))
                self.js(dispatch)
                self.assertIn('免费', self.js(f"{row(cruiser)}.querySelector('.dispatch-measures').textContent"))
                self.assertFalse(self.js(f"{row(cruiser)}.hasAttribute('aria-disabled')"))
                self.js(f"{row(cruiser)}.click();true")
                self.wait_for(lambda: game.actor == 1)
                self.assertEqual(game.history[-1][1], dict(type='end', contest=cruiser.uid, point='B'))
                self.assertEqual((player.energy, player.reserve), (0, 0))
            finally:
                self.release_window()

    def test_sector_sheet_focus_and_private_departure_arrival_receipts(self):
        from test_duel_sectors import berth, game as sector_game
        game = sector_game()
        ship = berth(game, 0, 'dusk', 'A', 1)
        hostile = berth(game, 1, 'dawn', 'home', 0)
        with tempfile.TemporaryDirectory() as directory, patch.object(DuelPanel, '_schedule_bot'):
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI"))
                self.panel.web.setFixedSize(990,760)
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.sector_battle && !modal && !byId('battle').inert"))
                navigation = self.js("""window.sectorCues=[];const originalCue=soundCue;
                    soundCue=key=>{sectorCues.push(key);originalCue(key)};
                    window.keepHand=byId('hand').firstElementChild;state.reduced_motion=false;
                    DuelSectors.choose('A');DuelSectors.choose('B');DuelSectors.choose('A');
                    JSON.stringify([byId('hand').firstElementChild===keepHand,document.activeElement.dataset.viewSector,
                                    document.querySelectorAll('.sector-outgoing').length<=1])""")
                self.assertEqual(json.loads(navigation), [True,'A',True])
                self.assertEqual(self.js("byId('sectorReceipt').textContent"), '')
                self.wait_for(lambda: self.js("!document.querySelector('.sector-outgoing')"))
                self.js("""state.reduced_motion=true;DuelSectors.choose('B');DuelSectors.choose('A');true""")
                self.assertTrue(self.js("""!byId('allyRow').getAnimations().length &&
                    document.querySelectorAll('.sector-chart-print').length===1"""))
                self.js("document.querySelector('[data-cmd=contest]').click();document.querySelector('[data-dispatch-point=home]').click();true")
                self.js(f"""const order=document.querySelector('[data-contest-ship="{ship.uid}"]');
                    order.focus();order.click();true""")
                self.wait_for(lambda: self.js("byId('sectorReceipt').textContent.includes('已出航')"))
                self.assertEqual(self.js("document.activeElement.dataset.viewSector"), 'A')
                self.assertIn('A 点 → 待命区', self.js("byId('sectorReceipt').textContent"))
                self.assertEqual(game.history[-1][1], dict(type='end', contest=ship.uid, point='home'))
                self.panel.publish()
                self.wait_for(lambda: self.js("DuelSectors.here()==='A'"))
                self.assertEqual(self.js("sectorCues.filter(k=>k==='sector_depart').length"), 1)
                game.apply(1, dict(type='end', contest=hostile.uid, point='B'))
                self.panel.publish()
                self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                while game.conquest.passages[0].get(ship.uid):
                    game.apply(game.actor, dict(type='end'))
                    self.panel.publish()
                    self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                text = self.js("byId('sectorReceipt').textContent")
                self.assertIn('已抵达', text)
                self.assertIn('待命区', text)
                self.assertNotIn(hostile.spec.name, text)
                self.assertTrue(self.js("""world.classList.contains('compact') &&
                    byId('sectorReceipt').scrollWidth<=byId('sectorReceipt').clientWidth+1"""))
                self.assertEqual(self.js("sectorCues.filter(k=>k==='sector_arrive').length"), 1)
                self.assertEqual(self.js("sectorCues.filter(k=>k==='sector_depart').length"), 1)
                self.assertTrue(self.js("""DuelAudio.setSettings({buttons:0,sfx:1,master:.8,muted:false});
                    !DuelAudio.canPlay('page')&&DuelAudio.canPlay('sector_depart')"""))
                self.assertTrue(self.js("""DuelAudio.setSettings({buttons:1,sfx:0});
                    DuelAudio.canPlay('page_back')&&!DuelAudio.canPlay('sector_arrive')"""))
                self.assertTrue(self.js("""DuelAudio.setSettings({muted:true});
                    !DuelAudio.canPlay('page')&&!DuelAudio.canPlay('sector_arrive')"""))
            finally:
                self.release_window()

    def test_sector_navigation_cross_fire_torpedo_and_air_orders(self):
        import random
        from test_duel_equipment import battlefield
        from wows_training.duel_conquest import ConquestGame, Passage
        game, blue, red = battlefield(('dusk', 'dawn', 'flight', 'cape'), ('reef', 'tide'))
        game.sector_battle = True
        game.battle_mode = 'conquest'
        chart = game.conquest = ConquestGame(random.Random(3), sector_battle=True)
        for side, fleet in enumerate((blue, red)):
            chart._sector_cards[side].update({c.uid: c for c in fleet.values()})
        for side, ship, point, slot in ((0, blue['dusk'], 'A', 0), (0, blue['dawn'], 'A', 1),
                                       (0, blue['flight'], 'A', 2), (1, red['reef'], 'B', 0)):
            ship.sector, ship.lane = point, slot
            chart.passages[side][ship.uid] = Passage(*chart.sectors.slot_position(side, point, slot), point, arrived=True)
        red['reef'].equipment.directly_detected = True
        moving=blue['cape']
        moving.sector, moving.lane = 'C', 0
        chart.passages[0][moving.uid] = Passage(*chart.sectors.slot_position(0, 'home', 3), 'C',
                                                origin_sector='home', origin_lane=3)
        chart.observe(game._players)
        gun, launcher, carrier = (json.dumps(blue[k].uid) for k in ('dawn', 'dusk', 'flight'))
        target = json.dumps(red['reef'].uid)
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI"))
                with patch.object(self.panel, '_schedule_bot'):
                    self.panel.solo = game
                    self.panel.publish()
                    self.wait_for(lambda: self.js("view?.sector_battle && !byId('sectorBar').hidden && !modal"))
                    self.js("""window.weaponPaths=[];const combat=DuelCombat;
                        window.DuelCombat={...combat,launch:(kind,from,to,muzzle)=>{
                          weaponPaths.push({kind,from,to,muzzle});return combat.launch(kind,from,to,muzzle);
                        }};
                        window.atSectorKey=(p,id)=>{
                          const b=byId('sectorBar').querySelector('[data-view-sector="'+id+'"]').getBoundingClientRect();
                          return !!p&&Math.hypot(p.x-b.x-b.width/2,p.y-b.y-b.height/2)<2;
                        };true""")
                    def sector(name):
                        self.js(f"byId('sectorBar').querySelector('[data-view-sector={name}]').click();true")
                    revision = game.revision
                    self.assertTrue(self.js(f"!qUid({carrier}) && !qUid({gun})"))
                    self.assertEqual(self.js("byId('enemyRow').querySelectorAll('.sector-contact').length"), 4)
                    self.js("window.homeCrop=document.querySelector('.seabed-print .sector-chart-print').style.backgroundPosition;true")
                    self.js("byId('chartHud').querySelector('[data-view-sector=C]').click();true")
                    self.assertTrue(self.js(f"!modal && DuelSectors.here()==='C' && qUid({json.dumps(moving.uid)}).textContent.includes('转场中')"))
                    self.assertTrue(self.js("""(() => {
                        const print=document.querySelector('.seabed-print'), current=print.lastElementChild;
                        return print.dataset.sector==='C' && current.style.backgroundImage.includes(view.conquest.map_id) &&
                          current.style.backgroundPosition!==homeCrop && print.children.length<=2;
                    })()"""))
                    sector('A')
                    self.assertEqual(self.js("byId('allyRow').querySelectorAll('.slot').length"), 4)
                    self.js(f"qUid({gun}).click();true")
                    self.js("byId('chartHud').click();true")
                    self.wait_for(lambda: self.js("modal==='chart'"))
                    self.js("activeDialog().querySelector('[data-view-sector=B]').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));true")
                    self.wait_for(lambda: self.js("DuelSectors.here()==='B' && !modal"))
                    self.assertTrue(self.js(f"selected==={gun} && qUid({target}).classList.contains('targetable')"))
                    self.js(f"qUid({target}).dispatchEvent(new FocusEvent('focusin',{{bubbles:true}}));true")
                    self.assertIn('命中率', self.js("byId('actionReadout').textContent"))
                    self.assertEqual(game.revision, revision)
                    sector('A')
                    self.js(f"qUid({launcher}).click();document.querySelector('[data-ability=torpedo]').click();"
                            "document.querySelector('[data-torpedo-lane]').click();true")
                    sector('B')
                    self.assertEqual(self.js("DuelTorpedoes.count()"), 0)
                    self.assertEqual(self.js("JSON.stringify([...byId('rightRail').querySelectorAll('[data-aim-lane]')].map(row=>row.dataset.aimLane))"),
                                     self.js("JSON.stringify([...byId('enemyRow').querySelectorAll('[data-torpedo-lane]')].map(button=>button.dataset.torpedoLane))"))
                    aim=next(a for a in game.view(0)['players'][0]['board'][0]['abilities'] if a['key']=='torpedo')['sector_aim']['B']['1']
                    self.assertIn(f"{aim['hit_chance']*100:g}%", self.js("byId('rightRail').querySelector('[data-aim-lane=\"1\"]').textContent"))
                    self.assertTrue(self.js("""(() => {
                        const shell=structuredClone(cardByUid(selected).abilities.find(a=>a.key==='torpedo'));
                        delete shell.sector_aim.B[1];
                        const preview=document.createElement('div');
                        preview.innerHTML=DuelTorpedoes.aimBrief(shell,actionOptions());
                        return preview.querySelector('[data-aim-lane="1"]')?.cells[1].textContent==='—' &&
                          preview.querySelector('[data-aim-lane="0"]')?.cells[1].textContent!=='—';
                    })()"""))
                    self.js("document.querySelector('[data-torpedo-lane=\"1\"]').click();document.querySelector('[data-cmd=fireTorpedoes]').click();true")
                    self.wait_for(lambda: game.revision > revision)
                    self.assertEqual(game.history[-1][1]['sector'], 'B')
                    self.assertEqual(game.history[-1][1]['lanes'], [1])
                    self.wait_for(lambda: self.js("byId('torpedoTrack').textContent.includes('B 点')"))
                    self.assertFalse(self.js("weaponPaths.some(p=>p.kind==='torpedo')"))
                    self.assertIn('盲投基础', self.js("byId('torpedoTrack').textContent"))
                    sector('home')
                    self.assertFalse(self.js("!!document.querySelector('#enemyRow .lane-watch')"))
                    sector('A')
                    self.js(f"qUid({carrier}).click();document.querySelector('[data-ability=flight]').click();true")
                    sector('B')
                    self.js("document.querySelector('[data-cmd=airSector]').click();true")
                    self.wait_for(lambda: self.js("view?.conquest?.air_patrols?.some(p=>p.sector==='B' && p.strike_available)"))
                    self.assertEqual(game.history[-1][1]['sector'], 'B')
                    self.assertTrue(self.js(f"selected==={carrier} && qUid({target}).classList.contains('targetable')"))
                    energy = game._players[0].energy
                    self.js(f"qUid({target}).click();true")
                    self.wait_for(lambda: not chart.air_patrols[0].strike_available)
                    self.wait_for(lambda: self.js("weaponPaths.some(p=>p.kind==='air'&&atSectorKey(p.from,'B'))"))
                    self.wait_for(lambda: self.js("weaponPaths.some(p=>['bomb','rocket'].includes(p.kind)&&p.to)"))
                    self.assertEqual(game._players[0].energy, energy)
                    self.wait_for(lambda: self.js(f"view.revision==={game.revision}"))
                    sector('A')
                    self.js(f"qUid({gun}).click();true")
                    sector('B')
                    self.js(f"qUid({target}).click();true")
                    self.wait_for(lambda: game.history[-1][1].get('type')=='attack')
                    self.assertEqual(game.history[-1][1]['target'], red['reef'].uid)
                    self.wait_for(lambda: self.js("weaponPaths.some(p=>p.kind==='cannon'&&atSectorKey(p.from,'A')&&p.to&&!p.muzzle)"))
            finally:
                self.release_window()

    def test_visible_target_evasion_belt_and_blind_lanes_through_webchannel(self):
        from test_duel_maneuver import torpedo_table
        from test_duel_sectors import berth
        game,launcher,victim = torpedo_table()
        gun = berth(game,0,'dawn','A',1)
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.resize(1400,900)
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI"))
                with patch.object(self.panel,'_schedule_bot'):
                    self.panel.solo = game
                    self.panel.publish()
                    self.wait_for(lambda: self.js("view?.sector_battle && !modal"))
                    self.js("byId('sectorBar').querySelector('[data-view-sector=A]').click();true")
                    self.js(f"qUid({json.dumps(gun.uid)}).click();qUid({json.dumps(victim.uid)}).dispatchEvent(new FocusEvent('focusin',{{bubbles:true}}));true")
                    self.wait_for(lambda:'还击命中率' in self.js("byId('actionReadout').textContent"))
                    self.assertIn('规避',self.js("byId('actionReadout').textContent"))
                    self.js("byId('chartHud').click();true")
                    self.wait_for(lambda:self.js("!!activeDialog()?.querySelector('.objective-forecasts')"))
                    self.assertIn('期望',self.js("activeDialog().querySelector('.objective-forecasts').textContent"))
                    self.js("activeDialog().querySelector('[data-modal=close]').click();true")
                    self.wait_for(lambda:self.js("!modal && !overlayClosing"))
                    self.js(f"qUid({json.dumps(launcher.uid)}).click();byId('rightRail').querySelector('[data-ability=torpedo]').click();true")
                    self.wait_for(lambda:self.js("!!byId('rightRail').querySelector('.aim-hull-detail')"))
                    text = self.js("byId('rightRail').querySelector('.torpedo-aim-brief').innerText")
                    for phrase in ('大和','舰中防雷 55%','1 线命中 1 点','盲投','规避'):
                        self.assertIn(phrase,text)
                    self.assertNotIn('必中',text)
                    self.assertTrue(self.js("""(() => {
                        const panel=byId('rightRail'), sheet=panel.querySelector('.torpedo-aim-brief');
                        return sheet.scrollWidth<=sheet.clientWidth+1 && panel.scrollWidth<=panel.clientWidth+1;
                    })()"""))
                    self.assertEqual(self.js("eventText({type:'hit',text:'大和 承受 0 点伤害',missed:true,evaded:true,impact:'cannon'},true)"),
                                     '大和 机动避开炮击')
                    self.assertTrue(self.js("DuelAudio.event({type:'hit',missed:true,amount:0,impact:'cannon'},seat)===false"))
                    self.assertIn('水听抵消 1 点',self.js("eventText({type:'hit',text:'大和 承受 0 点伤害',torpedo_section:'midship',torpedo_protection_pct:55,torpedo_hydro_saved:1},true)"))
            finally:
                self.release_window()

    def test_visible_air_torpedo_offer_and_feedback_distinguish_misses_from_protection(self):
        from test_duel_air_patrols import SectorAirTests
        game,carrier,target,_,_,sector = SectorAirTests().battle('ship_4279220208')
        key = next(w['launch'] for w in carrier.equipment.hangar.groups.values() if w['kind']=='Bomber')
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda:self.panel.web and self.js("!!window.DuelUI"))
                with patch.object(self.panel,'_schedule_bot'):
                    self.panel.solo = game
                    self.panel.publish()
                    self.wait_for(lambda:self.js("view?.sector_battle && !modal"))
                    self.js(f"byId('sectorBar').querySelector('[data-view-sector={carrier.sector}]').click();true")
                    self.js(f"qUid({json.dumps(carrier.uid)}).click();document.querySelector('[data-ability={key}]').click();true")
                    self.js(f"byId('sectorBar').querySelector('[data-view-sector={sector}]').click();document.querySelector('[data-cmd=airSector]').click();true")
                    self.wait_for(lambda:self.js("Object.keys(view.air_torpedo_previews||{}).length>0"))
                    self.js(f"qUid({json.dumps(target.uid)}).dispatchEvent(new FocusEvent('focusin',{{bubbles:true}}));true")
                    preview=self.js("byId('actionReadout').textContent")
                    for label in ('航空鱼雷命中率','基础 100%','规避','期望','防空'):
                        self.assertIn(label,preview)
                    self.assertTrue(self.js("""(() => {
                        const rect=byId('opponentHUD').getBoundingClientRect(),common={target:'flagship',amount:0};
                        const labels=[{missed:true,evaded:true},{missed:true},{torpedo_hydro_saved:1}].map(data=>{
                            hitFeedback({...common,...data},rect,null);
                            return [...byId('fx').querySelectorAll('.damage-slip')].at(-1)?.textContent;
                        });
                        return labels.join(',')==='机动规避,未命中,水听抵消 1 点';
                    })()"""))
            finally:
                self.release_window()

    def test_passing_and_stationed_contacts_share_a_cell_without_stealing_each_others_clicks(self):
        from PySide6.QtCore import QPoint
        from test_duel_sectors import berth, game
        from wows_training.duel_conquest import Passage
        table = game()
        gun = berth(table, 0, 'reef', 'A', 2)
        resident = berth(table, 1, 'dawn', 'A', 2)
        passing = berth(table, 1, 'foam', 'home', 1)
        chart = table.conquest
        chart.passages[1][passing.uid] = Passage(*chart.sectors.slot_position(1, 'A', 2), 'home',
                                                 origin_sector='B', origin_lane=2)
        gun_uid, resident_uid, passing_uid = map(json.dumps, (gun.uid, resident.uid, passing.uid))
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI"))
                with patch.object(self.panel, '_schedule_bot'):
                    self.panel.solo = table
                    self.panel.publish()
                    self.wait_for(lambda: self.js("view?.sector_battle && !modal"))
                    self.js("byId('sectorBar').querySelector('[data-view-sector=A]').click();true")
                    self.wait_for(lambda: self.js(f"""[{resident_uid},{passing_uid}].every(uid=>{{
                        const card=qUid(uid);
                        if(!card?.closest('#enemyRow [data-slot="2"] .traffic-manifest'))return false;
                        const r=card.getBoundingClientRect();
                        return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest('[data-uid]')===card;
                    }})"""))
                    proxy = self.panel.web.focusProxy() or self.panel.web
                    self.js(f"qUid({resident_uid}).focus();true")
                    QTest.keyClick(proxy, Qt.Key.Key_Tab)
                    self.wait_for(lambda: self.js(f"document.activeElement===qUid({passing_uid})"))
                    def click_card(uid, button):
                        rect=self.js(f"JSON.stringify(qUid({uid}).getBoundingClientRect())")
                        r=json.loads(rect)
                        point=QPoint(round(r['x']+r['width']/2), round(r['y']+r['height']/2))
                        QTest.mouseClick(proxy,button,Qt.KeyboardModifier.NoModifier,point)
                    click_card(passing_uid, Qt.MouseButton.RightButton)
                    self.wait_for(lambda: self.js("modal==='detail' && activeDialog().querySelector('h2').textContent==='春云'"))
                    self.js("activeDialog().querySelector('[data-modal=dismissDetail]').click();true")
                    self.wait_for(lambda: self.js("!modal && !overlayClosing"))
                    self.js(f"qUid({gun_uid}).click();true")
                    self.assertTrue(self.js(f"[{resident_uid},{passing_uid}].every(uid=>qUid(uid).classList.contains('targetable'))"))
                    click_card(resident_uid, Qt.MouseButton.LeftButton)
                    self.wait_for(lambda: table.history[-1][1].get('target')==resident.uid)
                    self.assertEqual(table.history[-1][1]['type'],'attack')
                    table.apply(0, dict(type='end'))
                    table.apply(1, dict(type='end'))
                    self.assertTrue(chart.in_reserve(1, passing))
                    self.panel.publish()
                    self.wait_for(lambda: self.js(f"""view.revision==={table.revision} && !qUid({passing_uid}) &&
                        !byId('enemyRow').querySelector('.traffic-manifest') &&
                        !!qUid({resident_uid}) && !byId('unlocatedFleet').hidden && byId('unlocatedCount').textContent==='1'"""))
            finally:
                self.release_window()

    def test_sector_radar_preview_and_in_transit_contact_through_table_controls(self):
        from test_duel_sectors import berth, game
        from wows_training.duel_conquest import Passage
        from wows_training.duel_engine import TRAINING_SHIPS
        keys = ('ship_3655218480', 'reef', 'ship_4179539408')  # 斯莫兰、得梅因、莫斯科
        table = game((*keys, 'daring', *[k for k in TRAINING_SHIPS if k not in (*keys, 'daring')][:6]))
        scouts = [berth(table, 0, key, 'B', lane) for lane, key in enumerate(keys)]
        weak_hydro = berth(table, 0, 'daring', 'B', 3)
        target = berth(table, 1, 'tide', 'A', 3)
        target.equipment.smoke = 'smoke'
        position = table.conquest.sectors.slot_position(1, 'A', 3)
        table.conquest.passages[1][target.uid] = Passage(*position, 'A', origin_sector='C', origin_lane=1)
        expected = [[['B 点', '1 号位'], ['侧翼择一', '2 号位']], [['B 点', '全区 1–4 号位']],
                    [['B 点', '全区 1–4 号位'], ['A 点', '4 号位'], ['C 点', '1 号位']]]

        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI"))
                self.panel.solo = table
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.sector_battle && !modal && !overlayClosing"))
                self.js("byId('sectorBar').querySelector('[data-view-sector=B]').click();true")
                for ship, zones in zip(scouts, expected):
                    self.js(f"qUid({json.dumps(ship.uid)}).click();true")
                    rows = self.js("""JSON.stringify([...document.querySelectorAll('#rightRail .radar-coverage dl>div')].map(
                        row=>[row.querySelector('dt').textContent,row.querySelector('dd').textContent]))""")
                    self.assertEqual(json.loads(rows), zones)
                    self.assertTrue(self.js("""byId('rightRail').querySelector('[data-ability=radar]').getAttribute('aria-describedby')
                        === byId('rightRail').querySelector('.radar-coverage').id"""))
                    self.assertTrue(self.js("enemy().board.length===1 && enemy().board[0].hidden && !enemy().board[0].uid"))
                self.assertTrue(self.js("""
                    const hydro=byId('rightRail').querySelector('.hydro-coverage');
                    hydro.querySelector('dl').textContent.includes('B 点3 号位') &&
                    hydro.textContent.includes('探雷半径3.5 km') &&
                    byId('rightRail').querySelector('[data-ability=hydro]').getAttribute('aria-describedby')===hydro.id
                """))
                self.js(f"qUid({json.dumps(weak_hydro.uid)}).click();true")
                self.assertTrue(self.js("""
                    const sheet=byId('rightRail').querySelector('.hydro-coverage');
                    sheet.textContent.includes('仅探雷') && sheet.textContent.includes('探雷半径3 km') &&
                    !sheet.textContent.includes('号位') && !sheet.textContent.includes('B 点')
                """))
                self.js(f"qUid({json.dumps(scouts[-1].uid)}).click();true")
                self.js("byId('rightRail').querySelector('[data-ability=radar]').click();true")
                self.wait_for(lambda: self.js("enemy().board[0].radar_contact_cell?.sector==='A'"))
                self.assertFalse(self.js("intent==='ability:radar'"))
                self.js("byId('sectorBar').querySelector('[data-view-sector=A]').click();true")
                self.js(f"qUid({json.dumps(target.uid)}).dispatchEvent(new MouseEvent('contextmenu',{{bubbles:true,cancelable:true}}));true")
                self.wait_for(lambda: self.js("modal==='detail' && activeDialog().textContent.includes('雷达锁定 · A 点 4 号位')"))
            finally:
                self.release_window()

    def test_native_radar_startup_clears_on_the_simulation_clock(self):
        from test_duel_equipment import battlefield
        key = 'ship_3550393712'
        game, blue, _ = battlefield((key,), ('daring',))
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None and self.js("!!window.DuelUI"))
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.phase==='main' && !modal && !overlayClosing"))
                select = f"if(selected!=={json.dumps(blue[key].uid)})qUid({json.dumps(blue[key].uid)}).click(); true"
                self.js(select)
                radar = "byId('rightRail').querySelector('[data-ability=radar]')"
                self.assertTrue(self.js(f"{radar}.disabled && {radar}.textContent.includes('04:30')"))
                for _ in range(14):
                    game.apply(game.actor,dict(type='end'))
                self.panel.publish()
                self.wait_for(lambda: self.js(f"view?.revision==={game.revision}"))
                self.js(select)
                self.assertTrue(self.js(f"!{radar}.disabled && !{radar}.textContent.includes('开局准备')"))
            finally:
                self.release_window()

    def test_sensor_controls_activate_without_a_target_picker(self):
        from test_duel_equipment import battlefield
        game, blue, _ = battlefield(('reef',), ('daring', 'foam'))
        scout = blue['reef']
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None and self.js("!!window.DuelUI"))
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("view?.phase==='main' && !modal && !overlayClosing"))
                for key in ('radar', 'hydro'):
                    uid = json.dumps(scout.uid)
                    self.js(f"if(selected!=={uid})qUid({uid}).click(); true")
                    self.js(f"byId('rightRail').querySelector('[data-ability={key}]').click(); true")
                    self.wait_for(lambda: scout.equipment.sensor_ticks.get(key,0)>0)
                    self.assertFalse(self.js(f"intent==='ability:{key}'"))
                self.assertGreater(scout.equipment.sensor_ticks['radar'],0)
            finally:
                self.release_window()

    def test_preussen_signature_updates_the_printed_firepower_until_turn_end(self):
        from wows_training.duel_torpedoes import deploy
        key = 'ship_3969857328'
        lineup = (key, *DEFAULT_SHIPS[:5])
        game = DuelGame(seed=44, first=0, lineups=(lineup, DEFAULT_SHIPS),
                        loadouts=({key: dict(name='普鲁士', rarity='红')}, {}))
        for seat in (0, 1):
            game.apply(seat, dict(type='mulligan', cards=[]))
        player = game._players[0]
        ship = next(c for c in player.deck + player.hand if c.spec.key == key)
        (player.deck if ship in player.deck else player.hand).remove(ship)
        deploy(player, ship)
        self.assertEqual(ship.attack, 6)
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None and self.js("!!window.DuelUI"))
                with patch.object(self.panel, '_schedule_bot'):
                    self.panel.solo = game
                    game.apply(0, dict(type='ability', card=ship.uid, ability='signature'))
                    self.panel.publish()
                    value = f"qUid({json.dumps(ship.uid)})?.querySelector('.c-bar .attack')"
                    self.wait_for(lambda: self.js(f"{value}?.classList.contains('raised') && {value}.textContent.includes('7')"))
                    self.assertEqual(self.js(f"getComputedStyle({value}).color"), 'rgb(7, 53, 34)')
                    game.apply(0, dict(type='end'))
                    self.panel.publish()
                    self.wait_for(lambda: self.js(f"!{value}?.classList.contains('raised') && {value}?.textContent.includes('6')"))
            finally:
                self.release_window()

    def test_blind_torpedo_contacts_notify_only_live_shooter_and_survive_compact_layout(self):
        game = DuelGame(seed=39, first=0, battle_mode='conquest')
        for side in (0, 1):
            game.apply(side, dict(type='mulligan', cards=[]))
        snapshot = game.view(0)
        snapshot['players'][1]['board'] = [dict(hidden=True, lane=0)]
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None and self.js("!!window.DuelUI"))
                self.panel.web.setFixedWidth(690)
                self.wait_for(lambda: self.js("innerWidth<=760"))
                self.js("window.contactView=" + json.dumps(snapshot) + ";true")
                self.js("""
                    window.contactCues=[];
                    const sounds=window.DuelAudio;
                    window.DuelAudio={...sounds,event(ev,seat){
                        if(ev.type==='torpedo_contact')contactCues.push(ev.amount);
                        return sounds.event(ev,seat);
                    }};
                    window.pushContacts=(revision,events,status='playing',quiet=false)=>{
                        const rows=events.map(([id,source,amount])=>({id,revision,type:'torpedo_contact',seat:source,
                            amount,text:'鱼雷命中未发现的敌舰 · 实际伤害 '+amount}));
                        receive({...state,screen:'game',mode:'room',room_status:status,reduced_motion:quiet,
                            view:{...contactView,revision,events:rows}});
                    };
                    pushContacts(10,[[60,0,1]]);
                    true
                """)
                self.assertTrue(self.js("byId('torpedoContact').hidden && !contactCues.length"))
                self.js("pushContacts(11,[[61,0,2],[62,0,3],[63,1,8]]);true")
                self.assertTrue(self.js("""(()=>{
                    const n=byId('torpedoContact'),r=n.getBoundingClientRect(),chart=byId('chartHud').getBoundingClientRect();
                    return !n.hidden && n.innerText.includes('盲雷命中 ×2') && n.innerText.includes('合计伤害 5') &&
                        r.width>0 && r.left>=0 && r.right<=innerWidth && r.bottom<=chart.top &&
                        byId('enemyRow').querySelectorAll('.unspotted-card').length===1 && contactCues.length===1;
                })()"""))
                self.js("pushContacts(11,[[61,0,2],[62,0,3],[63,1,8]]);showLog();true")
                self.assertTrue(self.js("""contactCues.length===1 && Array.from(document.querySelectorAll('.event-log li'),
                    n=>n.textContent).join('|')==='鱼雷命中未发现的敌舰 · 实际伤害 2|鱼雷命中未发现的敌舰 · 实际伤害 3'"""))
                self.js("closeDialog(true);pushContacts(11,[[62,0,3]],'reconnecting');pushContacts(14,[[65,0,7]]);true")
                self.assertTrue(self.js("byId('torpedoContact').hidden && contactCues.length===1"))
                self.js("pushContacts(15,[[66,0,0]],'playing',true);true")
                self.assertTrue(self.js("""world.classList.contains('quiet') && !byId('torpedoContact').hidden &&
                    byId('torpedoContact').innerText.includes('实际伤害 0') && contactCues.join(',')==='2,0'"""))
            finally:
                self.release_window()

    def test_board_effects_follow_public_status_and_reduced_motion(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None and self.js("!!window.DuelUI"))
                game = DuelGame(seed=91, first=0)
                for seat in (0, 1):
                    game.apply(seat, dict(type='mulligan', cards=[]))
                spec = CATALOG['dusk']
                ship = _Card('effect-probe', spec, spec.hp, ready=True, lane=0)
                game._players[0].board[:] = [ship]
                ship.equipment.smoke = 'fuel_smoke'
                self.panel.solo = game
                self.panel.publish()
                self.wait_for(lambda: self.js("qUid('effect-probe')?.querySelectorAll('.c-art .ship-fx-fog i').length===3"))
                self.assertFalse(self.js("qUid('effect-probe').innerText.includes('防空')"))
                self.assertTrue(self.js("""(() => {
                    const card=qUid('effect-probe'), mark=card.querySelector(':scope > .rank-ribbon');
                    return mark && !mark.textContent.trim() && !card.querySelector('.rarity-badge')
                        && mark.alt==='普通舰船' && mark.getAttribute('src')==='folio_art/ribbon-white.webp'
                        && mark.offsetHeight > mark.offsetWidth*2 && Math.abs(mark.offsetTop)<=2
                        && getComputedStyle(card.querySelector('.c-bar')).backgroundImage.includes('ledger-white.webp')
                        && getComputedStyle(card.querySelector('.cost')).backgroundImage.includes('ledger-tab.webp');
                })()"""))
                self.wait_for(lambda: self.js("!modal && !overlayClosing"))
                self.js("inspectCard(cardByUid('effect-probe')); true")
                inspected = self.js("byId('inspect').innerText")
                self.assertIn('防空', inspected)
                self.assertIn('5.6 km', inspected)
                self.js("document.fonts.load('900 24px \"Fleet Engraved Figures\"', '914').then(f=>window.figuresLoaded=f.length); true")
                self.wait_for(lambda: self.js("window.figuresLoaded>0"))
                self.js("document.fonts.load('700 22px \"Fleet QingKe\"', '岛风').then(f=>window.titleLoaded=f.length); true")
                self.wait_for(lambda: self.js("window.titleLoaded>0"))
                self.win.motion.set_enabled(False, persist=False)
                self.wait_for(lambda: self.js("getComputedStyle(qUid('effect-probe').querySelector('.ship-fx i')).animationName==='none'"))
                ship.equipment.smoke = ''
                ship.equipment.radar_locked = True
                self.panel.publish()
                self.wait_for(lambda: self.js("!!qUid('effect-probe')?.querySelector('.ship-fx-radar') && !document.querySelector('.ship-fx-fog')"))
                ship.equipment.radar_locked = False
                self.panel.publish()
                self.wait_for(lambda: self.js("!qUid('effect-probe')?.querySelector('.ship-fx')"))
            finally:
                self.release_window()

    def test_retired_hull_does_not_reset_saved_account_deck_or_preferences(self):
        with tempfile.TemporaryDirectory() as directory:
            retired = 'ship_4189009168'  # Avenger, present in the earlier card catalog.
            self.assertNotIn(retired, CATALOG)
            kept = ['citadel', 'cape', 'dawn', 'wake', 'reef']
            pref = dict(lineup=[retired, *kept], achievements=['watch'], mapped_account=['asia', '100'],
                        featured_ships={'asia:100':retired, 'eu:200':'cape'},
                        audio={'muted':True, 'master':.4, 'sfx':.2})
            (Path(directory) / 'duel-deck.json').write_text(json.dumps(pref), encoding='utf8')
            self.win = MainWindow(directory)
            try:
                panel = self.win.duel_panel
                self.assertEqual(panel.mapped_account, ('asia', '100'))
                self.assertTrue(panel.get_audio()['muted'])
                self.assertEqual(panel.honors, ('watch',))
                self.assertEqual(panel.featured_ships, {'eu:200':'cape'})
                profile = example_profile()
                profile['ships'].append(dict(profile['ships'][0], ship_id='4189009168'))
                panel.selected_fleet = 'paper-9'
                panel.fleet = snapshot_loadout(profile)
                self.assertNotIn(retired, panel.fleet)
                self.assertEqual(panel._require_mapped_lineup(), (*kept, 'tide'))
                self.assertEqual(panel._featured_ship(), '')
                with self.assertRaises(ValueError):
                    panel._set_deck(pref['lineup'], [])
                panel._set_deck(list(panel._require_mapped_lineup()), [])
                saved = json.loads(panel.pref_path.read_text(encoding='utf8'))
                self.assertNotIn(retired, saved['lineup'])
                self.assertEqual(saved['mapped_account'], ['asia', '100'])
            finally:
                self.release_window()

    def test_hidden_or_nonrandom_profile_never_populates_personal_deck(self):
        profile = example_profile()
        self.assertEqual(snapshot_loadout(dict(profile, account_status='private')), {})
        self.assertEqual(snapshot_loadout(dict(profile, mode='pvp_solo')), {})
        ship = profile['ships'][0]
        self.assertEqual(snapshot_loadout(dict(profile, ships=[dict(ship, tier=11)])), {})
        ungraded = dict(profile, ships=[dict(ship, ship_battle_power=None)])
        project_duel_cards(ungraded['ships'], 'pvp', ungraded)
        self.assertEqual(snapshot_loadout(ungraded)['cape']['rarity'], '白')

    def test_room_bridge_separates_viewpoint_from_personal_history_and_action_authority(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            panel = self.win.duel_panel
            game = DuelGame(seed=14)
            room = SimpleNamespace(role='guest', seat=None, view_seat=1, is_observer=True,
                                   member_id='viewer', series_id='first', room_code='room', status='finished',
                                   ruleset='career', config=game.config.as_dict(), names=['甲','乙'],
                                   avatars=['',''], members=[], ready=[True,True], can_prepare=False,
                                   pending=False, act=Mock())
            room.view_snapshot = lambda: dict(game.view(room.view_seat), phase='finished', winner=0)
            packets = []
            panel.bridge.changed.connect(lambda raw: packets.append(json.loads(raw)))
            try:
                with patch.object(panel, 'web', True), patch.object(panel, 'room', room):
                    panel.publish()
                    self.assertEqual(packets[-1]['seat'], 1)
                    self.assertTrue(packets[-1]['spectating'])
                    self.assertIsNone(packets[-1]['room_seat'])
                    self.assertFalse(panel.history_path.exists())
                    with self.assertRaisesRegex(ValueError, '观战'):
                        panel.dispatch(dict(type='action', series_id='first', revision=0, action={'type':'end'}))
                    room.series_id, room.seat, room.is_observer = 'second', 1, False
                    with self.assertRaisesRegex(ValueError, '本轮比赛已更新'):
                        panel.dispatch(dict(type='action', series_id='first', revision=0, action={'type':'end'}))
                    room.act.assert_not_called()
                    panel.publish()
                    panel.publish()
                    self.assertEqual([row['winner'] for row in panel._history()], ['loss'])
            finally:
                self.release_window()

    def test_account_scope_validates_selected_roster_without_adding_global_cards(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            try:
                panel = self.win.duel_panel
                with self.assertRaisesRegex(ValueError, '映射账号'):
                    panel._require_mapped_lineup()
                profile = example_profile()
                panel.selected_fleet = profile['snapshot_id']
                panel.fleet = snapshot_loadout(dict(profile, ships=profile['ships'][:1]))
                self.assertEqual(panel._mapped_lineup(), ('cape',))
                with self.assertRaisesRegex(ValueError, '至少六艘'):
                    panel._require_mapped_lineup()
                panel.fleet = snapshot_loadout(dict(profile, ships=[r for r in profile['ships']
                                                                   if r['ship_id'] != CATALOG['dawn'].ship_id]))
                self.assertEqual(set(panel._require_mapped_lineup()), (set(DEFAULT_SHIPS) - {'dawn'}) | {'citadel'})
                with self.assertRaisesRegex(ValueError, '当前映射账号'):
                    panel._set_deck(list(DEFAULT_SHIPS), list(DEFAULT_ACHIEVEMENTS))
            finally:
                self.release_window()

    def test_public_na_profile_stays_visible_when_fleet_fetch_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            career = self.win.query_center_panel.career
            ships = [dict(account_id=201, ship_id=int(CATALOG[key].ship_id),
                          pvp=dict(battles=180, wins=100, damage_dealt=9000000, frags=170))
                     for key in DEFAULT_SHIPS]
            career.catalog = {str(row['ship_id']): dict(tier=10, species='Destroyer') for row in ships}

            def transport(url, params, timeout, cancel):
                account_id = params['account_id']
                if url.endswith('/account/info/'):
                    return dict(status='ok', data={account_id: dict(
                        account_id=int(account_id), nickname='NA Profile' if account_id == '201' else 'Asia Profile',
                        hidden_profile=False, statistics={'pvp': dict(battles=1080, wins=600)})})
                if account_id == '201' and ship_fetch_failed:
                    raise TimeoutError()
                return dict(status='ok', data={account_id: [dict(row, account_id=int(account_id)) for row in ships]})

            career.transport = transport
            ship_fetch_failed = True
            self.win.show()
            try:
                with (patch.object(career, '_query_enabled', return_value=True),
                      patch.object(career, '_application_id', return_value='fixture-application-key')):
                    asia = career.refresh('asia', '101')
                    na = career.refresh('na', '201')
                    self.assertEqual((asia['status'], na['status'], na['ships_status']), ('ok', 'partial', 'error'))
                    self.win.show_page(DUEL_PAGE)
                    self.wait_for(lambda: self.panel.web is not None)
                    self.wait_for(lambda: self.js("document.querySelectorAll('[data-profile-pick]').length===2"))
                    self.assertTrue(self.js("""[...document.querySelectorAll('[data-profile-pick]')].some(row =>
                        ['NA Profile', '北美服', '船仓读取失败'].every(text => row.textContent.includes(text)))"""))
                    self.js("""[...document.querySelectorAll('[data-profile-pick]')].find(row =>
                        row.textContent.includes('NA Profile')).click(); true""")
                    self.wait_for(lambda: self.panel.selected_fleet == str(na['snapshot_id']))
                    self.wait_for(lambda: self.js("byId('fleetMeta').textContent.includes('请在战绩查询刷新账号')"))
                    self.assertTrue(self.js("byId('soloButton').disabled"))

                    ship_fetch_failed = False
                    refreshed = career.refresh('na', '201')
                    self.assertEqual(refreshed['status'], 'ok')
                    self.panel._sync_fleet()
                    self.panel.publish()
                    self.assertEqual(self.panel.selected_fleet, str(refreshed['snapshot_id']))
                    self.assertEqual(set(self.panel.fleet), set(DEFAULT_SHIPS))
                    self.wait_for(lambda: self.js("!byId('soloButton').disabled"))
            finally:
                self.release_window()

    def test_account_switch_remaps_grades_and_awards_then_follows_latest_public_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            try:
                a = dict(example_profile(), modes=['pvp'], status='ok')
                b = dict(a, region='eu', account_id='201', snapshot_id='paper-10', nickname='其他账号',
                         ships=[dict(r, ship_battle_power=2000) for r in a['ships']
                                if r['ship_id'] != CATALOG['dawn'].ship_id])
                project_duel_cards(b['ships'], 'pvp', b)
                career = Mock()
                career.list_profiles.return_value = [a, b]
                career.profile.side_effect = lambda *args, snapshot_id: next(
                    row for row in career.list_profiles.return_value if row['snapshot_id'] == snapshot_id)
                query = SimpleNamespace(profile=a, career=career)
                mapped_b = [
                    dict(id='battle_spots', status='earned'),
                    dict(id='account_age_4', status='earned'),
                    dict(id='account_age', status='earned'),
                    dict(id='destroyer_elite', status='locked'),
                    dict(id='unknown_rule', status='earned'),
                ]
                with (patch.object(self.win, 'query_center_panel', query),
                      patch('wows_training.desktop.duel_panel.player_ratings', side_effect=lambda _, p: dict(
                          power=95000 if p['region'] == 'eu' else 28000,
                          achievement_gallery=mapped_b if p['region'] == 'eu' else
                          [dict(id='battle_agro', status='earned')]))):
                    panel = self.win.duel_panel
                    panel._sync_fleet()
                    self.assertEqual(set(panel.fleet_options), {'paper-9', 'paper-10'})
                    self.assertFalse(panel.mapping_saved)
                    panel._select_fleet('paper-9')
                    self.assertEqual(panel.career_power, 28000)
                    self.assertEqual(panel._mapped_honors(), ('bulwark',))
                    self.assertEqual(panel._achievement_slots(), 1)
                    panel._set_featured_ship('dawn')
                    panel._select_fleet('paper-10')
                    self.assertEqual(panel.career_power, 95000)
                    self.assertEqual(panel.fleet['cape']['rarity'], '白')
                    self.assertEqual(set(panel.earned_titles), {'watch', card_key('account_age_10')})
                    self.assertEqual(set(panel._mapped_honors()), set(panel.earned_titles))
                    self.assertEqual(panel._achievement_slots(), 2)
                    self.assertEqual(panel._featured_ship(), '')
                    with self.assertRaisesRegex(ValueError, '已解锁'):
                        panel._set_deck(list(panel._mapped_lineup()), ['watch', 'bulwark'])
                    panel._set_deck(list(panel._mapped_lineup()), ['watch'])
                    self.assertEqual(panel._mapped_honors(), ('watch',))
                    with self.assertRaisesRegex(ValueError, '当前映射账号'):
                        panel._set_featured_ship('dawn')
                    panel._set_featured_ship('citadel')
                    panel._select_fleet('paper-9')
                    self.assertEqual(panel._featured_ship(), 'dawn')
                    panel._select_fleet('paper-10')
                    self.assertEqual(panel._featured_ship(), 'citadel')
                    updated = dict(b, snapshot_id='paper-11')
                    career.list_profiles.return_value = [a, updated]
                    restored = DuelPanel(self.win)
                    restored._sync_fleet()
                    self.assertEqual(restored.selected_fleet, 'paper-11')
                    self.assertEqual(restored._featured_ship(), 'citadel')
                    restored._set_featured_ship('')
                    self.assertEqual(restored._featured_ship(), '')
                    career.list_profiles.return_value = [a, dict(updated, status='private', account_status='private')]
                    restored._sync_fleet()
                    self.assertEqual((restored.selected_fleet, restored.earned_titles), ('', []))
                    self.assertEqual(restored._mapped_honors(), ())
                    self.assertIsNone(restored.career_power)
                    self.assertFalse(restored.mapping_saved)
                    restored.deleteLater()
            finally:
                self.release_window()

    def test_selected_projection_controls_solo_command_and_loan_lesson_keeps_base_stats(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            try:
                panel = self.win.duel_panel
                panel.room = DuelRoomController(panel)
                query = SimpleNamespace(profile=example_profile(), detail={'power': 97_156})
                with patch.object(self.win, 'query_center_panel', query):
                    panel._sync_fleet()
                    panel._select_fleet('paper-9')
                    messages = []
                    panel.bridge.changed.connect(lambda raw: messages.append(json.loads(raw)))
                    with patch.object(panel, 'web', True):
                        panel.publish()
                    opening, cap = command_limits(97_156)
                    self.assertEqual(messages[-1]['career_command'], dict(opening_command=opening, command_cap=cap))
                    panel.dispatch(dict(type='solo', fleet='paper-9',lineup=list(panel.lineup)[:6],achievements=[]))
                    def limits():
                        return [(p['opening_command'], p['command_cap']) for p in panel.solo.view(0)['players']]
                    self.assertEqual(limits(), [(opening, cap), command_limits(None)])
                    panel.dispatch(dict(type='home'))
                    panel.dispatch(dict(type='lessonStart'))
                    self.assertEqual(limits(), [command_limits(None)] * 2)
                    with patch.object(panel, 'web', True):
                        panel.publish()
                    self.assertIsNone(messages[-1]['career_command'])
                    panel.dispatch(dict(type='home'))
                    query.detail = {}
                    query.profile['rating'] = {'battle_power': 97_156}
                    panel._sync_fleet()
                    self.assertIsNone(panel.career_power)
                    panel.dispatch(dict(type='solo', fleet='paper-9',lineup=list(panel.lineup)[:6],achievements=[]))
                    self.assertEqual(limits(), [command_limits(None)] * 2)
            finally:
                self.release_window()

    def test_solo_class_limits_gate_draft_swaps_and_restrict_both_seats(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.query_center_panel.profile = example_profile()
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda:self.panel.web and self.js("!!document.querySelector('[data-profile-pick]')"))
                self.js("document.querySelector('[data-profile-pick]').click();true")
                self.wait_for(lambda:self.js("!byId('soloButton').disabled && !modal"))
                self.js("""byId('soloButton').click();window.limitDD=document.querySelector('[data-class-limit=DD]');
                    limitDD.value='0';limitDD.dispatchEvent(new Event('change',{bubbles:true}));true""")
                self.assertTrue(self.js("document.querySelector('[data-modal=startSolo]').disabled"))
                self.js("""limitDD.value='2';limitDD.dispatchEvent(new Event('change',{bubbles:true}));
                    document.querySelector('[data-modal=startSolo]').click();true""")
                self.assertTrue(self.js("deckDraft.ships.size===5 && byId('saveFleet').disabled"))
                self.js("byId('modal').querySelector('[data-deck-card=wake]').click();true")
                self.assertTrue(self.js("""deckSwap==='wake' && document.querySelector('[data-roster=cape]').disabled &&
                    !document.querySelector('[data-roster=tide]').disabled"""))
                self.js("document.querySelector('[data-roster=tide]').click();document.querySelector('[data-deck-card=citadel]').click();true")
                self.assertTrue(self.js("deckDraft.ships.size===6 && !byId('saveFleet').disabled"))
                with patch.object(self.panel,'_schedule_bot'):
                    self.js("byId('saveFleet').click();true")
                    self.wait_for(lambda:self.panel.solo is not None)
                    game=self.panel.solo
                    self.assertEqual(dict(game.config.class_limits),{'DD':2})
                    self.assertEqual(game.view(0)['conquest']['target'], 1000)
                    for p in game._players:
                        hulls=[c for c in p.hand+p.deck if c.spec.kind=='ship']
                        self.assertEqual(len(hulls),6)
                        self.assertLessEqual(sum(c.spec.ship_class=='DD' for c in hulls),2)
            finally:
                self.release_window()

    def test_twelve_ship_archive_keeps_achievement_and_rarity_details_accessible(self):
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            profile = example_profile()
            keys = tuple(dict.fromkeys((*DEFAULT_SHIPS, 'squall', 'foam', 'shoal', 'meridian',
                                        'citadel', 'solstice', 'estuary', 'vampire', 'battery')))
            existing = {row['ship_id'] for row in profile['ships']}
            profile['ships'].extend(dict(ship_id=CATALOG[key].ship_id, tier=10, battles=180,
                                         ship_battle_power=0) for key in keys if CATALOG[key].ship_id not in existing)
            project_duel_cards(profile['ships'], 'pvp', profile)
            self.win.query_center_panel.profile = profile
            self.win.query_center_panel.detail = {'achievement_gallery': [
                dict(id=id, status='earned') for id in ('battle_spots','battle_agro','account_age','destroyer_elite')
            ]}
            self.win.show()
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda:self.panel.web and self.js("!!document.querySelector('[data-profile-pick]')"))
                self.panel.web.setFixedSize(660,580)
                self.js("document.querySelector('[data-profile-pick]').click();true")
                self.wait_for(lambda:self.js("!byId('soloButton').disabled && !modal"))
                self.assertEqual(len(self.panel.lineup),6)
                self.js("""byId('soloButton').click();
                    document.querySelector('[data-match-option=ship_count]').value='12';
                    document.querySelector('[data-match-option=honor_count]').value='4';
                    document.querySelector('[data-modal=startSolo]').click();true""")
                self.wait_for(lambda:self.js("modal==='deck'"))
                self.assertTrue(self.js("""window.rosterSearch=id=>{
                    const input=byId('fleetSearch');input.value=catalogIndex.get(id).name;
                    input.dispatchEvent(new Event('input',{bubbles:true}));
                    return byId('fileGrid').querySelector('[data-deck-card="'+id+'"]');
                }; rosterSearch('cape').querySelector('.photo-sheet').click();
                modal==='detail' && byId('modal').textContent.includes('稀有度命中')
                    && byId('modal').textContent.includes('+4 个百分点')"""))
                self.js("byId('modal').querySelector('[data-modal=dismissDetail]').click();true")
                self.wait_for(lambda:self.js("modal==='deck' && !overlayClosing"))
                self.assertTrue(self.js("""window.availableArchiveKeys=[...fleetShipKeys].filter(k=>!deckDraft.ships.has(k));
                    availableArchiveKeys.slice(0,6).forEach(id=>rosterSearch(id).click());deckDraft.ships.size===12"""))
                self.assertTrue(self.js("""rosterSearch(availableArchiveKeys[6]).click();
                    !!byId('swappableRoster').querySelector('.swap-note') && deckDraft.ships.size===12"""))
                self.js("""byId('swappableRoster').querySelector('[data-cancel-swap]').click();
                    byId('modal').querySelector('[data-deck-tab=achievement]').click();true""")
                self.wait_for(lambda:self.js("modal==='deck' && !!byId('fileGrid').querySelector('[data-deck-card]')"))
                self.assertTrue(self.js("""[...earnedTitles].filter(id=>!deckDraft.honors.has(id)).forEach(id=>{
                      byId('fileGrid').querySelector('[data-deck-card="'+id+'"]').click();
                    });
                    byId('roster-heading-honors').click();
                    const roster=byId('swappableRoster'), commit=byId('saveFleet');
                    deckDraft.honors.size===4 && roster.scrollTop>0 && !commit.disabled
                    && byId('roster-heading-ships').textContent.includes('12 / 12')
                    && commit.getBoundingClientRect().bottom<=innerHeight"""))
                with patch.object(self.panel,'_schedule_bot'):
                    self.js("byId('saveFleet').click();true")
                    self.wait_for(lambda:self.panel.solo is not None)
                game=self.panel.solo
                self.assertEqual(game.config.ship_count,12)
                self.assertEqual(game.config.honor_count,4)
                for side in game._players:
                    self.assertEqual(sum(c.spec.kind=='ship' for c in side.hand+side.deck),12)
                self.assertEqual(sum(c.spec.kind=='achievement' for c in game._players[0].hand+game._players[0].deck),4)
                self.assertEqual(len(self.panel.lineup),6)
            finally:
                self.release_window()

    def test_published_class_limits_control_both_room_rosters_before_opening_hand(self):
        endpoint, _ = self.relay()
        with tempfile.TemporaryDirectory() as directory:
            host, guest = (MainWindow(str(Path(directory)/role)) for role in ('host','guest'))
            try:
                for window in (host,guest):
                    profile = example_profile()
                    if window is guest:
                        profile.update(region='na',account_id='200',snapshot_id='guest-9',nickname='美服房客')
                        for ship in profile['ships']:
                            ship['ship_battle_power'] = 28000 if ship['ship_id']==CATALOG['reef'].ship_id else 0
                        project_duel_cards(profile['ships'],'pvp',profile)
                    window.query_center_panel.profile = profile
                    window.query_center_panel.detail = {'power':97156 if window is host else 20000}
                    window.show()
                    window.show_page(DUEL_PAGE)
                    self.panel = window.duel_panel
                    self.wait_for(lambda:self.panel.web and self.js("!!document.querySelector('[data-profile-pick]')"))
                    self.js("document.querySelector('[data-profile-pick]').click();true")
                    self.wait_for(lambda:self.js("!byId('roomButton').disabled && !modal"))
                    self.js("byId('roomButton').click();true")
                    self.wait_for(lambda:self.panel.lobby and self.panel.lobby.isVisible())
                home, away = host.duel_panel, guest.duel_panel
                lobby = home.lobby
                self.assertEqual(lobby.rules.currentData(),'career')
                self.assertIsNone(lobby.findChild(QLabel,'duelLobbySub'))
                self.assertEqual(lobby.match_fields['score_target'].currentData(), 1000)
                lobby.server.setText(endpoint)
                lobby.password.setText('test-fleet')
                for cls,limit in (('DD',2),('CV',0)):
                    field=lobby.class_fields[cls]
                    field.setCurrentIndex(field.findData(limit))
                lobby.submit.click()
                self.wait_for(lambda:home.room.status=='waiting' and home.room.room_code)
                other=away.lobby
                other.tabs.setCurrentIndex(1)
                other.server.setText(endpoint)
                other.target.setText(home.room.room_code)
                other.password.setText('test-fleet')
                other.submit.click()
                self.wait_for(lambda:home.room.status==away.room.status=='preparing')
                self.assertIn('驱逐舰 ≤ 2',other.match_readout.text())
                self.assertIn('航空母舰 禁用',other.match_readout.text())
                for panel in (away,home):
                    self.panel=panel
                    self.wait_for(lambda:self.js("state.room_can_prepare && !view"))
                    self.assertTrue(panel.lobby.pick.isVisible())
                    panel.lobby.pick.click()
                    self.wait_for(lambda:self.js("modal==='deck' && matchDraft?.mode==='room'"))
                    self.assertTrue(self.js("byId('saveFleet').disabled && deckDraft.ships.size===5"))
                    self.js("byId('modal').querySelector('[data-deck-card=citadel]').click();true")
                    self.assertFalse(self.js("byId('saveFleet').disabled"))
                    self.js("byId('saveFleet').click();true")
                    if panel is away:
                        self.wait_for(lambda:home.room.ready==[False,True] and away.room.ready==[False,True])
                        self.assertIsNone(home.room.current_view)
                        self.assertTrue(away.lobby.isVisible())
                        self.assertIn('已准备',home.lobby.seat_states[away.room.seat].text())
                self.wait_for(lambda:home.room.status==away.room.status=='playing')
                for panel in (home,away):
                    self.panel=panel
                    self.wait_for(lambda:self.js("view?.phase==='mulligan'"))
                    self.assertEqual(panel.room.config['class_limits'], {'DD':2,'CV':0})
                    self.assertEqual(panel.room.current_view['conquest']['target'], 1000)
                    self.assertTrue(self.js("state.ruleset==='career' && view.players[0].command_cap===13 && view.players[1].command_cap===12"))
                    self.assertEqual([(p['opening_command'], p['command_cap']) for p in panel.room.current_view['players']],
                                     [command_limits(97156),command_limits(20000)])
                for seat, gold, white in ((0,'cape','reef'),(1,'reef','cape')):
                    player=home.room._game._players[seat]
                    specs={card.spec.key:card.spec for card in player.hand+player.deck}
                    self.assertEqual((specs[gold].rarity,specs[white].rarity),('金','白'))
                    self.assertEqual(specs[gold].attack,CATALOG[gold].attack+2)
                self.assertEqual(tuple(home.lineup), DEFAULT_SHIPS)
            finally:
                for window in (guest,host):
                    self.win=window
                    self.release_window()

    def test_window_close_cleans_waiting_lobby_and_active_match(self):
        endpoint, _ = self.relay()
        guest = DuelRoomController()
        self.addCleanup(guest.leave)
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            try:
                self.win.query_center_panel.profile = example_profile()
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web is not None)
                self.panel._select_fleet('paper-9')
                self.panel.dispatch({'type': 'lobby'})
                self.assertTrue(self.panel.lobby.isVisible())
                room = self.panel.room
                self.assertTrue(room.host('演习舰队', '入房口令', relay_url=endpoint))
                self.wait_for(lambda: room.status == 'waiting')
                self.win.close()
                self.wait_for(lambda: room.role == 'idle')
                self.assertIsNone(room._transport)
                self.assertFalse(self.panel.lobby.isVisible())
                self.win.show()
                self.win.show_page(DUEL_PAGE)
                self.assertTrue(room.host('演习舰队', '入房口令', relay_url=endpoint))
                self.wait_for(lambda: room.status == 'waiting')
                self.assertTrue(guest.join(room.invite, '另一席', '入房口令'))
                self.wait_for(lambda: room.status == guest.status == 'preparing')
                self.assertTrue(room.submit_deck())
                self.assertTrue(guest.submit_deck())
                self.wait_for(lambda: room.status == guest.status == 'playing')
                self.win.close()
                self.wait_for(lambda: guest.role == room.role == 'idle')
                for endpoint_room in (guest, room):
                    self.assertIsNone(endpoint_room._transport)
                    self.assertIsNone(endpoint_room.current_view)
                    self.assertFalse(endpoint_room._grace.isActive())
                    self.assertFalse(endpoint_room._retry.isActive())
            finally:
                self.release_window()
