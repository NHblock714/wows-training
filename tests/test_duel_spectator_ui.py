"""Exercise the host's spectator table through the local WebChannel and room relay."""
import json
import tempfile
import unittest

import test_duel_panel as tabletop
from wows_training.desktop.duel_room import DuelRoomController
from wows_training.desktop.main_window import MainWindow
from wows_training.desktop.navigation import DUEL_PAGE


class SpectatorInterfaceTests(unittest.TestCase):
    setUpClass = classmethod(tabletop.DuelPanelTests.setUpClass.__func__)
    wait_for = tabletop.DuelPanelTests.wait_for
    js = tabletop.DuelPanelTests.js
    relay = tabletop.DuelPanelTests.relay
    release_window = tabletop.DuelPanelTests.release_window

    def test_observing_host_switches_hands_without_actions_or_replaying_events(self):
        endpoint, _ = self.relay()
        with tempfile.TemporaryDirectory() as directory:
            self.win = MainWindow(directory)
            self.panel = self.win.duel_panel
            self.win.show()
            visitors = [DuelRoomController() for _ in range(2)]
            try:
                self.win.show_page(DUEL_PAGE)
                self.wait_for(lambda: self.panel.web and self.js("!!window.DuelUI && !!bridge"))
                self.js("if(modal)closeDialog(true);byId('roomButton').click();true")
                self.wait_for(lambda: self.panel.lobby and self.panel.lobby.isVisible())
                host, lobby = self.panel.room, self.panel.lobby
                lobby.entry_role.setCurrentIndex(lobby.entry_role.findData(True))
                lobby.server.setText(endpoint)
                lobby.name.setText('港务观测员')
                lobby.password.setText('试验口令')
                lobby.submit.click()
                self.wait_for(lambda: host.status == 'waiting' and host.room_code)
                for i,(visitor,name) in enumerate(zip(visitors,('晨潮舰队','夜航舰队'))):
                    self.assertTrue(visitor.join(host.room_code,name,'试验口令',relay_url=endpoint))
                    self.wait_for(lambda: visitor.seat==i and visitor.can_prepare)
                    self.assertTrue(visitor.submit_deck())
                    self.wait_for(lambda: host.ready[i])
                self.wait_for(lambda: host.status=='playing' and self.js("watching() && view?.phase==='mulligan' && !modal"))
                self.assertTrue(self.js("!byId('watchSelector').hidden && !byId('roomDesk').hidden && byId('exitMatch').hidden"))
                def check_hand(side):
                    faces = self.js("JSON.stringify([...byId('hand').querySelectorAll('[data-uid]')].map(n=>n.dataset.uid))")
                    self.assertEqual(json.loads(faces),[card.uid for card in host._game._players[side].hand])
                check_hand(0)
                revision = host._game.revision
                self.js("""window.switchEvents=0;const eventsBefore=animateEvents;
                    animateEvents=(...args)=>{switchEvents++;return eventsBefore(...args)};
                    byId('watchSelector').querySelector('[data-watch-seat="1"]').click();true""")
                self.wait_for(lambda: self.js("seat===1 && !modal"))
                check_hand(1)
                self.assertEqual(self.js("switchEvents"),0)
                self.assertTrue(self.js("!byId('rightRail').querySelector('[data-cmd=play],[data-cmd=pass],[data-cmd=endPlain]')"))
                self.js("byId('hand').querySelector('button').click();true")
                self.wait_for(lambda: self.js("modal==='detail'"))
                self.assertEqual(host._game.revision,revision)
                self.panel.web.setFixedSize(650,740)
                self.wait_for(lambda:self.js("innerWidth<=650"))
                self.assertTrue(self.js("""(() => {
                    const nav=byId('watchSelector').getBoundingClientRect(),room=byId('roomDesk').getBoundingClientRect();
                    const mast=document.querySelector('.mast');
                    return nav.width>0 && room.left>=nav.right && room.right<=mast.clientWidth+1
                       && mast.scrollWidth<=mast.clientWidth+1;
                })()"""))
                self.js("closeDialog(true);byId('roomDesk').click();true")
                self.wait_for(lobby.isVisible)
                self.assertTrue(host.is_observer)
                self.assertIn('港务观测员',lobby.audience.text())
                self.assertEqual([label.text() for label in lobby.seat_names],['晨潮舰队','夜航舰队'])
                self.assertFalse(lobby.enroll.isVisible())
                host._publish()
                self.assertTrue(lobby.isVisible())
                lobby.return_table.click()
                self.wait_for(lambda: not lobby.isVisible())
                self.assertEqual(host._game.revision,revision)
                host._game.conquest.remaining_seconds=0
                host._game.conquest.score=[500,420]
                host._game._finish_check()
                host._publish()
                self.wait_for(lambda:self.js("modal==='finish' && !!document.querySelector('[data-modal=roomLobby]')"))
                self.assertTrue(self.js("!document.querySelector('[data-modal=seriesReady],[data-modal=home]')"))
                self.js("document.querySelector('[data-modal=roomLobby]').click();true")
                self.wait_for(lobby.isVisible)
                self.assertTrue(lobby.review.isVisible())
                self.assertEqual(lobby.enroll.text(),'报名下一轮')
                self.assertTrue(lobby.stand_down.isVisible())
                previous=host.series_id
                lobby.enroll.click()
                self.wait_for(lambda:host.series_id!=previous and host.can_prepare)
                self.assertTrue(all(m['seat'] is None for m in host.members if not m['host']))
                self.assertTrue(lobby.review.isVisible())
                lobby.pick.click()
                self.wait_for(lambda:self.js("modal==='fleet' && !!document.querySelector('[data-modal=roomLobby]')"))
                self.js("document.querySelector('[data-modal=roomLobby]').click();true")
                self.wait_for(lobby.isVisible)
            finally:
                self.release_window()
                for visitor in visitors:
                    visitor.leave()
