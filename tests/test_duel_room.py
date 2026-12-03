"""Verify card-table authority and private views through a real loopback relay."""
import json
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import test_tactical_central_room as relay_fixture
from test_duel_sectors import berth
from wows_training.desktop.duel_lobby import DuelLobby
from wows_training.desktop.duel_room import DuelRoomController, _packet
from wows_training.desktop.tactical_relay_transport import RelayClient, RelayServer
from wows_training.desktop.tactical_relay_tunnel import MAX_MESSAGE_BYTES, encode_message
from wows_training.duel_engine import CATALOG, DEFAULT_SHIPS, RULES_VERSION, TRAINING_SHIPS, DuelGame
from wows_training.duel_match import command_limits, command_power_band


class DuelRoomTests(unittest.TestCase):
    relay = relay_fixture.TacticalCentralRoomTests.relay
    wait_for = relay_fixture.TacticalCentralRoomTests.wait_for

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        self.doCleanups()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def room(self):
        room = DuelRoomController()
        self.addCleanup(room.leave)
        return room

    def test_glorioso_can_enter_a_standard_exercise_but_not_a_career_room(self):
        room = self.room()
        lineup = [*DEFAULT_SHIPS[:-1], 'ship_3550426544']
        deck = dict(lineup=lineup, honors=[])
        with self.assertRaisesRegex(ValueError, '测试舰'):
            room._validated_deck(dict(deck, grades={}, command_band=0))
        room.ruleset = 'standard'
        self.assertEqual(room._validated_deck(deck)[0], tuple(lineup))

    def start(self, ruleset=None, loadout=None, account_power=None):
        endpoint, _ = self.relay()
        host = self.room()
        self.assertTrue(host.set_deck(loadout=loadout, account_power=account_power))
        policy = {'ruleset': ruleset} if ruleset is not None else {}
        self.assertTrue(host.host('舰桥', '试验口令', relay_url=endpoint,
                                  config={'hp_percent':100,'score_target':1000}, **policy))
        self.wait_for(lambda: host.status == 'waiting')
        return host, endpoint

    def ready_both(self, host, guest):
        self.wait_for(lambda: host.status == guest.status == 'preparing')
        self.assertIsNone(host._game)
        self.assertIsNone(guest.current_view)
        self.assertTrue(host.submit_deck(),host.message)
        self.assertTrue(guest.submit_deck(),guest.message)
        self.wait_for(lambda: host.status == guest.status == 'playing')

    def add_guest(self, host, endpoint):
        guest = self.room()
        self.assertTrue(guest.join(host.room_code, '潮汐', '试验口令', relay_url=endpoint))
        self.ready_both(host, guest)
        self.assertEqual(guest.current_view, host._game.view(1))
        self.assertEqual(host.current_view, host._game.view(0))
        return guest

    def test_best_of_three_intermission_resumes_and_concurrent_confirmations_are_once_only(self):
        endpoint, _ = self.relay()
        host = self.room()
        self.assertTrue(host.host('舰桥','试验口令', relay_url=endpoint, config={'best_of':3}))
        self.wait_for(lambda: host.status == 'waiting')
        guest = self.add_guest(host, endpoint)
        game = host._game
        first = game.actor
        for n in (1,2):
            game.conquest.remaining_seconds = 0
            game.conquest.score = [500,450]
            game._finish_check()
            host._publish()
            self.wait_for(lambda: guest.current_view['phase']=='finished')
            self.assertEqual(guest.current_view['series']['wins'], [n,0])
            if n == 2:
                break
            self.assertEqual(host.status, 'playing')
            host._transport.disconnect(host._members[guest.member_id].peer)
            self.wait_for(lambda: host.status == guest.status == 'reconnecting')
            self.wait_for(lambda: host.status == guest.status == 'playing')
            request = guest.current_view['legal'][0]
            stale = guest.current_view['revision']
            self.assertTrue(host.act(request, stale))
            self.assertTrue(guest.act(request, stale))
            self.wait_for(lambda: guest.current_view['series']['round']==2 and not guest.pending)
            self.assertEqual(game.actor, 1-first)
            self.assertEqual(guest.current_view, game.view(1))
            self.assertFalse(guest.current_view['players'][0]['hand'])
            self.assertFalse(host.act(request,stale))
        self.assertEqual((host.status, guest.status), ('finished','finished'))
        self.assertFalse(guest.current_view['legal'])

    def test_password_two_seats_and_per_seat_projections(self):
        host, endpoint = self.start()
        intruder = self.room()
        self.assertTrue(intruder.join(host.invite, '来访', '不同口令'))
        self.wait_for(lambda: intruder.role == 'idle')
        self.assertIn('密码', intruder.message)
        self.assertEqual(host.status, 'waiting')
        guest = self.add_guest(host, endpoint)
        self.assertEqual(guest.names, ['舰桥', '潮汐'])
        self.assertEqual(guest.seat, 1)
        self.assertFalse(guest.current_view['players'][0]['hand'])
        self.assertFalse(host.current_view['players'][1]['hand'])
        self.assertTrue(guest.current_view['players'][1]['hand'])
        self.assertNotIn('seed', guest.current_view)
        self.assertIsNone(guest._game)
        self.assertTrue(intruder.join(host.invite, '旁观者', '试验口令'))
        self.wait_for(lambda: intruder.status == 'playing' and intruder.current_view is not None)
        self.assertTrue(intruder.is_observer)
        self.assertIsNone(intruder.seat)
        self.assertEqual(intruder.current_view['legal'], [])
        self.assertFalse(intruder.submit_deck())
        intruder.leave()
        self.wait_for(lambda: len(host.members) == len(guest.members) == 2)
        self.assertEqual(host.status, 'playing')
        guest.leave()
        self.wait_for(lambda: len(host.members) == 1)
        self.assertEqual(host.role, 'host')
        self.assertTrue(host.room_code)

    def assert_perspective(self, observer, game, side):
        self.assertTrue(observer.is_observer)
        self.assertIsNone(observer.seat)
        self.assertEqual(observer.view_seat, side)
        view = observer.current_view
        self.assertEqual(view['weapon_previews'], {})
        self.assertIsNotNone(view)
        self.assertEqual(view['seat'], side)
        self.assertEqual(view['revision'], game.revision)
        self.assertEqual(view['legal'], [])
        seat_view = game.view(side)
        self.assertEqual(view['players'], seat_view['players'])
        self.assertEqual(view['events'], seat_view['events'])
        self.assertEqual(view['conquest'], seat_view['conquest'])
        self.assertTrue(view['players'][side]['hand'])
        self.assertFalse(view['players'][1-side]['hand'])

    def test_observing_host_two_remote_seats_and_late_viewer_are_independent(self):
        endpoint, _ = self.relay()
        host, left, right, watcher = (self.room() for _ in range(4))
        self.assertTrue(host.host('主持人', '观战密码', relay_url=endpoint, spectate=True))
        self.wait_for(lambda: host.status == 'waiting')
        self.assertTrue(left.join(host.invite, '甲选手', '观战密码'))
        self.wait_for(lambda: left.seat == 0)
        self.assertTrue(right.join(host.invite, '乙选手', '观战密码'))
        self.wait_for(lambda: right.seat == 1 and left.can_prepare and right.can_prepare)
        self.assertTrue(left.submit_deck())
        self.assertTrue(right.submit_deck())
        self.wait_for(lambda: all(r.status=='playing' for r in (host,left,right)))
        game = host._game
        self.assertIsNotNone(game)
        self.assertTrue(watcher.join(host.invite, '解说', '观战密码'))
        self.wait_for(lambda: watcher.status == 'playing' and len(watcher.members)==4)
        self.assertEqual(host.names,['甲选手','乙选手'])
        self.assertTrue(all(r._game is None for r in (left,right,watcher)))
        self.assertEqual({row['id'] for row in watcher.members},{r.member_id for r in (host,left,right,watcher)})
        self.assertEqual([row['name'] for row in watcher.members if row['host']],['主持人'])
        self.assertTrue(host.watch_seat(1))
        self.assert_perspective(host, game, 1)
        self.assert_perspective(watcher, game, 0)
        self.assertFalse(host.act(game.bot_action()))
        self.assertFalse(watcher.act(game.bot_action()))

        player_packets = []
        for client in (left,right):
            client._transport.message.connect(lambda payload, client=client:
                player_packets.append((client.seat,payload)) if isinstance(payload.get('view'),dict) else None)
        received = []
        host._transport.message.connect(lambda peer, payload: received.append(payload.get('id')))
        for client in (watcher, (left,right)[game.actor]):
            revision = game.revision
            if client is watcher:
                # Replay a normal player request through an authenticated spectator's tunnel.
                request_id = '9'*24
                self.assertTrue(client._transport.send(_packet('action', group=host.series_id, id=request_id,
                    revision=revision, action=game.bot_action())))
            else:
                # A player may not request the private perspective of the other seat.
                request_id = '8'*24
                self.assertTrue(client._transport.send(_packet('watch',group=host.series_id,id=request_id,side=1-client.seat)))
            self.wait_for(lambda: request_id in received)
            self.assertEqual(game.revision,revision)
            if client is not watcher:
                self.assertEqual(client.current_view,game.view(client.seat))
        self.assertTrue(watcher.watch_seat(1))
        self.wait_for(lambda: watcher.current_view['seat']==1 and not watcher.pending)
        self.assert_perspective(watcher, game, 1)
        identity = watcher.member_id
        host._transport.disconnect(host._members[identity].peer)
        self.wait_for(lambda: watcher.status=='reconnecting')
        self.assertEqual((left.status,right.status,host.status),('playing',)*3)
        who = game.actor
        self.assertTrue((left,right)[who].act(dict(type='mulligan',cards=[])))
        self.wait_for(lambda: host._game.revision==1 and not (left,right)[who].pending)
        self.wait_for(lambda: watcher.status=='playing' and watcher.current_view['revision']==game.revision)
        self.assertEqual(watcher.member_id,identity)
        self.assert_perspective(watcher,game,1)
        self.assertEqual(left.current_view,game.view(0))
        self.assertEqual(right.current_view,game.view(1))
        self.assertTrue(player_packets)
        for recipient, packet in player_packets:
            self.assertEqual(packet['view']['seat'],recipient)
            self.assertFalse(packet['view']['players'][1-recipient]['hand'])

    def test_bo3_keeps_combatants_at_intermission_then_room_chooses_next_series(self):
        endpoint, _ = self.relay()
        host, incumbent, substitute = (self.room() for _ in range(3))
        first = patch('wows_training.desktop.duel_room.secrets.randbelow',return_value=1)
        first.start()
        self.addCleanup(first.stop)
        rules = {'best_of':3,'score_target':1400,'class_limits':{'CV':0}}
        self.assertTrue(host.host('房主','赛组',relay_url=endpoint,config=rules))
        self.wait_for(lambda:host.status=='waiting')
        self.assertTrue(incumbent.join(host.invite,'首局客席','赛组'))
        self.ready_both(host,incumbent)
        game, old_group, code = host._game, host.series_id, host.room_code
        self.assertTrue(substitute.join(host.invite,'轮换成员','赛组'))
        self.wait_for(lambda:substitute.status=='playing')
        msg = dict(type='mulligan',cards=[])
        # Capture a real, valid first-series request before the revision counter resets.
        with patch('wows_training.desktop.duel_room.RelayClient.send',autospec=True,
                   side_effect=RelayClient.send) as outbound:
            self.assertTrue(incumbent.act(msg,0))
            self.wait_for(lambda:not incumbent.pending and game.revision==1)
            old_packet = next(call.args[1] for call in outbound.call_args_list if call.args[1]['op']=='action')
        for round_no in (1,2):
            game.conquest.remaining_seconds=0
            game.conquest.score=[600,300]
            game._finish_check()
            host._publish()
            self.wait_for(lambda: all(r.current_view['phase']=='finished' for r in (incumbent,substitute)))
            if round_no==1:
                self.assertFalse(substitute.set_participation(True))
                self.assertFalse(host.set_participation(False))
                self.assertFalse(substitute.act(dict(type='series_ready',round=1)))
                self.assertTrue(incumbent.act(dict(type='series_ready',round=1)))
                self.wait_for(lambda:not incumbent.pending)
                self.assertTrue(host.act(dict(type='series_ready',round=1)))
                self.wait_for(lambda:incumbent.current_view['series']['round']==2
                              and substitute.current_view['series']['round']==2)
                self.assertEqual((host.series_id,incumbent.seat,substitute.seat),(old_group,1,None))

        self.wait_for(lambda:all(r.status=='finished' for r in (host,incumbent,substitute)))
        self.assertEqual(host.current_view['series']['wins'],[2,0])
        self.assertTrue(substitute.set_participation(True))
        self.wait_for(lambda:substitute.seat==0 and host.series_id!=old_group)
        self.assertEqual(host.room_code,code)
        self.assertEqual(host.config['class_limits'],{'CV':0})
        self.assertFalse(host.can_prepare)
        self.assertTrue(host.is_observer)
        self.assertIsNone(incumbent.seat)
        self.assertEqual(host.ready,[False,False])
        self.assertTrue(incumbent.set_participation(True))
        self.wait_for(lambda:incumbent.seat==1 and not incumbent.pending)
        self.assertTrue(incumbent.set_participation(False))
        self.wait_for(lambda:incumbent.is_observer and not incumbent.pending)
        self.assertFalse(incumbent.can_prepare)
        self.assertTrue(incumbent.set_participation(True))
        self.wait_for(lambda:incumbent.seat==1 and not incumbent.pending)
        self.assertTrue(incumbent.submit_deck())
        self.wait_for(lambda:host.ready==[False,True])
        self.assertIsNone(substitute.current_view)
        self.assertTrue(substitute.submit_deck())
        self.wait_for(lambda:all(r.status=='playing' for r in (host,incumbent,substitute)))
        next_game=host._game
        self.assertIsNot(next_game,game)
        self.assertEqual(next_game.revision,0)
        self.assertEqual(next_game.series_wins,[0,0])
        self.assertEqual(host.names,['轮换成员','首局客席'])
        self.assertIn(msg,next_game.legal_actions(1))
        self.assertEqual(host.last_result['series_id'],old_group)
        self.assertEqual(host.last_result['names'],['房主','首局客席'])
        self.assertEqual(host.last_result['view']['series']['wins'],[2,0])
        # Same member, seat, revision and legal operation. Only the BO identifier is stale.
        received = []
        host._transport.message.connect(lambda peer, packet: received.append(packet.get('id')))
        for delayed in (old_packet, dict(old_packet, id='7'*24)):
            self.assertTrue(incumbent._transport.send(delayed))
            self.wait_for(lambda:delayed['id'] in received)
            self.assertEqual(next_game.revision,0)
        self.assertTrue(incumbent.act(msg,0))
        self.wait_for(lambda:not incumbent.pending and next_game.revision==1)
        self.assertEqual(next_game.history,[(1,msg)])
        self.assertEqual(incumbent.current_view,next_game.view(1))

    def test_offline_competitor_reserves_seat_then_lobby_survives_grace_expiry(self):
        host, endpoint = self.start()
        guest = self.add_guest(host, endpoint)
        spectator = self.room()
        self.assertTrue(spectator.join(host.invite, '记录员', '试验口令', spectate=True))
        self.wait_for(lambda: spectator.current_view is not None and spectator.is_observer)
        group, invite = host.series_id, host.invite
        with patch('wows_training.desktop.duel_room._GRACE_MS', 600):
            host._transport.disconnect(host._members[guest.member_id].peer)
            self.wait_for(lambda: host.status=='reconnecting')
            self.assertFalse(host.act(host._game.bot_action()))
            self.assertFalse(spectator.set_participation(True))
            self.wait_for(lambda: host.series_id!=group and host._game is None)
        self.wait_for(lambda: spectator.series_id==host.series_id and spectator.current_view is None)
        self.assertEqual(host.invite, invite)
        self.assertEqual(host.role,'host')
        self.assertEqual({m['name'] for m in host.members},{'舰桥','记录员'})
        self.assertTrue(host.is_observer)
        self.assertTrue(spectator.set_participation(True))
        self.wait_for(lambda:spectator.seat==0 and not spectator.pending)
        self.assertTrue(host.set_participation(True))
        self.assertEqual(host.seat,1)
        self.assertTrue(host.submit_deck())
        self.assertTrue(spectator.submit_deck())
        self.wait_for(lambda:host._game and spectator.current_view is not None)
        self.assertEqual(spectator.current_view,host._game.view(0))
        self.assertEqual(host.current_view,host._game.view(1))

    def test_simultaneous_next_bo_signups_from_three_guests_only_fill_two_seats(self):
        host, endpoint = self.start()
        incumbent = self.add_guest(host, endpoint)
        attendees = [incumbent, self.room(), self.room()]
        for index, person in enumerate(attendees[1:], 1):
            self.assertTrue(person.join(host.invite, f'观众{index}', '试验口令'))
            self.wait_for(lambda: person.is_observer and person.current_view is not None)
        game, old_group = host._game, host.series_id
        game.conquest.remaining_seconds = 0
        game.conquest.score = [500,400]
        game._finish_check()
        host._publish()
        self.wait_for(lambda: all(person.status=='finished' for person in attendees))

        # Queue all three while every client still holds the same final scorecard.
        acknowledgements = set()
        requests = set()
        for person in attendees:
            person._transport.message.connect(lambda packet: acknowledgements.add(packet['ack'])
                                              if packet.get('op')=='control' else None)
            self.assertEqual(person.series_id,old_group)
            self.assertTrue(person.set_participation(True))
            requests.add(person._pending)
        self.wait_for(lambda: requests <= acknowledgements and all(
            person.series_id==host.series_id!=old_group and not person.pending for person in attendees))
        self.assertEqual(sorted(person.seat for person in attendees if person.seat is not None), [0,1])
        self.assertEqual(sum(person.is_observer for person in attendees), 1)
        self.assertTrue(host.is_observer)
        self.assertEqual(host.status,'preparing')
        self.assertEqual(host.ready,[False,False])
        self.assertIsNone(host._game)
        for person in attendees:
            self.assertEqual(person.members,host.members)

    def test_action_authority_revision_idempotency_and_resume(self):
        host, endpoint = self.start()
        guest = self.add_guest(host, endpoint)
        game = host._game
        while game.actor == 0:
            self.assertTrue(host.act(game.bot_action()))
            self.wait_for(lambda: guest.current_view['revision'] == game.revision)
        revision = game.revision
        action = game.bot_action()
        self.assertFalse(host.act(action))
        self.assertEqual(game.revision, revision)
        self.assertFalse(guest.act(action, revision + 1))
        stale = _packet('action', group=guest.series_id, id='c' * 24, revision=revision + 1, action=action)
        notices = []
        guest.notice.connect(notices.append)
        self.assertTrue(guest._transport.send(stale))
        self.wait_for(lambda: bool(notices))
        self.assertEqual(game.revision, revision)
        command = _packet('action', group=guest.series_id, id='a' * 24, revision=revision, action=action)
        self.assertTrue(guest._transport.send(command))
        self.wait_for(lambda: guest.current_view['revision'] == revision + 1)
        self.assertTrue(guest._transport.send(command))
        QTest.qWait(100)
        self.assertEqual(game.revision, revision + 1)
        prior = guest.current_view
        token = guest._resume
        host._transport.disconnect(host._members[guest.member_id].peer)
        self.wait_for(lambda: host.status == guest.status == 'reconnecting')
        self.assertFalse(host.act(game.bot_action()))
        self.wait_for(lambda: host.status == guest.status == 'playing')
        self.assertEqual(guest._resume, token)
        self.assertEqual(guest.current_view, prior)

    def test_rejoining_guest_keeps_required_timed_window_and_does_not_apply_twice(self):
        host, endpoint = self.start()
        guest = self.room()
        hull, key = 'ship_3550361584', 'timed_smoke'
        self.assertTrue(guest.set_deck((hull, *DEFAULT_SHIPS[:5])))
        self.assertTrue(guest.join(host.room_code, '潮汐', '试验口令', relay_url=endpoint))
        self.ready_both(host, guest)
        game = host._game
        while game.phase == 'mulligan' or game.actor == 0:
            actor = host if game.actor == 0 else guest
            action = dict(type='mulligan', cards=[]) if game.phase == 'mulligan' else dict(type='end')
            self.assertTrue(actor.act(action))
            self.wait_for(lambda: guest.current_view['revision'] == game.revision and not guest.pending)
        ship = berth(game, 1, hull, 'home', 0)
        toggle = dict(type='ability', card=ship.uid, ability=key)
        host._publish()
        self.wait_for(lambda: toggle in guest.current_view['legal'])
        self.assertTrue(guest.act(toggle))
        self.wait_for(lambda: key in ship.equipment.timed_enabled and not guest.pending)
        snapshot = guest.current_view
        self.assertNotIn(toggle, snapshot['legal'])
        host._transport.disconnect(host._members[guest.member_id].peer)
        self.wait_for(lambda: host.status == guest.status == 'reconnecting')
        self.wait_for(lambda: host.status == guest.status == 'playing')
        self.assertEqual(guest.current_view, snapshot)
        self.assertTrue(guest.act(dict(type='end')))
        self.wait_for(lambda: game.actor == 0 and not guest.pending)
        applied = [e for e in guest.current_view['events'] if e.get('timed_phase') == 'applied']
        self.assertEqual([(e['key'], e['duration_remaining']) for e in applied], [(key, 60)])
        self.assertFalse(any(e.get('key') == key for e in host.current_view['events']))
        self.assertTrue(host.act(dict(type='end')))
        self.wait_for(lambda: toggle in guest.current_view['legal'])
        self.assertTrue(guest.act(toggle))
        self.wait_for(lambda: key not in ship.equipment.timed_enabled and not guest.pending)
        self.assertEqual(ship.equipment.timed_remaining[key], 60)

    def test_smoke_salvos_broadcast_only_observed_shooters_and_anonymous_hits_survive_resume(self):
        host, endpoint = self.start()
        with patch('wows_training.desktop.duel_room.secrets.randbits', return_value=37), \
                patch('wows_training.desktop.duel_room.secrets.randbelow', return_value=0):
            guest = self.add_guest(host, endpoint)
        game = host._game
        while game.phase == 'mulligan':
            self.assertTrue((host if game.actor == 0 else guest).act(dict(type='mulligan',cards=[])))
            self.wait_for(lambda: guest.current_view['revision'] == game.revision and not guest.pending)

        light = berth(game,0,'tide','A',1)
        heavy = berth(game,0,'dawn','A',2)
        target = berth(game,1,'dusk','A',1)
        for ship in (light,heavy):
            ship.equipment.radar_designated = True
            game.smoke.emit_station(game,0,ship,125,.1)
            ship.equipment.radar_designated = False
        target.equipment.radar_designated = True
        target.equipment.reloading = 1
        defender = game._players[1]
        defender.trap = next(c for c in defender.deck+defender.hand if c.spec.key=='smoke')
        (defender.deck if defender.trap in defender.deck else defender.hand).remove(defender.trap)
        defender.reserve = 1
        game._sync_screens_and_sensors()
        game.conquest.observe(game._players)
        host._publish()
        self.wait_for(lambda: len(guest.current_view['players'][0]['board']) == 2)

        def shoot(ship):
            game._rng.seed(1)
            self.assertTrue(host.act(dict(type='attack',card=ship.uid,target=target.uid,shell='HE')))
            self.wait_for(lambda: guest.current_view['phase']=='reaction')

        def pass_shot():
            self.assertTrue(guest.act(dict(type='pass')))
            self.wait_for(lambda: guest.current_view['phase']=='main' and not guest.pending)

        def hidden(view):
            packet=json.dumps(view,ensure_ascii=False)
            for ship in (light,heavy):
                self.assertNotIn(ship.uid,packet)
                self.assertNotIn(ship.spec.name,packet)
            self.assertEqual(view['players'][0]['board'],[{'hidden':True}]*2)
            self.assertFalse(any(c['side']==0 for c in view['conquest']['contacts']))
            self.assertEqual({(z['sector'], z['lane']) for z in view['smoke_zones']}, {('A',1),('A',2)})

        hidden(guest.current_view)
        shoot(light)
        hidden(guest.current_view)
        self.assertEqual(guest.current_view['pending'], dict(attacker=None,target=target.uid,shell=None))
        hp=target.hp
        pass_shot()
        hidden(guest.current_view)
        hits=[e for e in guest.current_view['events'] if e['type']=='hit']
        self.assertEqual(len(hits),1)
        self.assertEqual(set(hits[0]),{'type','id','revision','text','seat','target','target_seat','amount'})
        self.assertEqual(hits[0]['amount'],hp-target.hp)
        self.assertGreater(hits[0]['amount'],0)
        self.assertFalse(any(e['type'] in ('attack','initiative') for e in guest.current_view['events']))
        host._transport.disconnect(host._members[guest.member_id].peer)
        self.wait_for(lambda:host.status==guest.status=='reconnecting')
        self.wait_for(lambda:host.status==guest.status=='playing')
        hidden(guest.current_view)
        self.assertEqual(guest.current_view,game.view(1))

        shoot(heavy)
        # A declaration may still be interrupted. Only an actual muzzle flash identifies the gun.
        hidden(guest.current_view)
        self.assertIsNone(guest.current_view['pending']['attacker'])
        pass_shot()
        view=guest.current_view
        hull=next(c for c in view['players'][0]['board'] if not c.get('hidden'))
        self.assertEqual((hull['name'],hull['sector'],hull['lane']),(heavy.spec.name,'A',2))
        self.assertTrue(any(c['label']==heavy.spec.name and c['status']=='spotted' for c in view['conquest']['contacts']))
        self.assertNotIn(light.uid,json.dumps(view))
        self.assertTrue(any(e['type']=='hit' and e.get('card')==heavy.uid and e.get('impact')=='cannon'
                            for e in view['events']))

    def test_guest_cannon_ammunition_is_validated_and_broadcast(self):
        host, endpoint = self.start()
        guest = self.add_guest(host, endpoint)
        game = host._game
        while game.phase == 'mulligan' or game.actor == 0:
            actor = host if game.actor == 0 else guest
            action = dict(type='mulligan', cards=[]) if game.phase == 'mulligan' else dict(type='end')
            self.assertTrue(actor.act(action))
            self.wait_for(lambda: guest.current_view['revision'] == game.revision and not guest.pending)

        shooter, target = berth(game,1,'tide','A',0), berth(game,0,'cape','A',0)
        target.equipment.radar_designated = True
        target.equipment.reloading = 1
        game._rng.seed(1)
        host._publish()

        def preview():
            return guest.current_view['attack_previews'].get(shooter.uid, {}).get(target.uid)

        self.wait_for(preview)
        self.assertEqual(set(preview()['shells']), {'HE', 'AP'})
        hp = target.hp
        he = preview()['shells']['HE']
        revision = game.revision
        attack = dict(type='attack', card=shooter.uid, target=target.uid, shell='SAP')
        self.assertTrue(guest.act(attack))
        self.wait_for(lambda: not guest.pending)
        self.assertEqual((game.revision, target.hp), (revision, hp))
        self.assertTrue(guest.act(dict(attack, shell='HE')))
        self.wait_for(lambda: guest.current_view['revision'] == revision + 1)
        self.assertEqual((target.hp, target.burn_turns), (he['target_hp'], int(he['can_ignite'])))
        self.assertEqual(guest.current_view, game.view(1))
        self.assertFalse(guest.current_view['players'][0]['hand'])

    def test_ten_hulls_per_seat_sync_and_resume_over_the_original_relay(self):
        self._check_large_roster_sync(10)

    def test_twelve_hulls_per_seat_sync_and_resume_over_the_original_relay(self):
        self._check_large_roster_sync(12)

    def _check_large_roster_sync(self, ship_count):
        endpoint,_ = self.relay()
        host,guest = self.room(),self.room()
        lineup = TRAINING_SHIPS[:ship_count]
        for room in (host,guest):
            self.assertTrue(room.set_deck(lineup, loadout={key: {'rarity': '金'} for key in lineup}))
        config = {'ship_count': ship_count, 'turn_seconds': 0, 'class_limits': {'DD': 5, 'CV': 0, 'SS': 0}}
        self.assertTrue(host.host('主机','试验口令',relay_url=endpoint,config=config))
        self.wait_for(lambda:host.status=='waiting')
        with patch('wows_training.desktop.duel_room.secrets.randbits',return_value=37), \
                patch('wows_training.desktop.duel_room.secrets.randbelow',return_value=1):
            self.assertTrue(guest.join(host.room_code,'客机','试验口令',relay_url=endpoint))
            self.ready_both(host, guest)
        self.assertEqual(guest.config['class_limits'], config['class_limits'])
        game = host._game
        while game.phase == 'mulligan':
            self.assertTrue((host if game.actor==0 else guest).act(dict(type='mulligan',cards=[])))
            self.wait_for(lambda:guest.current_view['revision']==game.revision and not guest.pending)
        for side in (0,1):
            for i,key in enumerate(lineup):
                ship = berth(game,side,key,('A','B','C')[i//4],i%4)
                self.assertEqual(ship.spec.rarity, '金')
                ship.equipment.radar_designated = True
        game._players[1].energy = 10
        token = guest._resume
        with patch.object(host._transport,'send',wraps=host._transport.send) as outbound:
            host._publish()
            self.wait_for(lambda:len(guest.current_view['players'][0]['board'])==ship_count)
            self.assertEqual(guest.current_view,game.view(1))
            host._transport.disconnect(host._members[guest.member_id].peer)
            self.wait_for(lambda:host.status==guest.status=='reconnecting')
            self.wait_for(lambda:host.status==guest.status=='playing')
            self.assertEqual(guest._resume,token)
            self.assertEqual(guest.current_view,game.view(1))
            sizes = {m['op']:len(encode_message(m))-4 for _,m in (call.args for call in outbound.call_args_list)
                     if m['op'] in ('state','welcome')}
            self.assertEqual(set(sizes),{'state','welcome'})
            self.assertTrue(all(256*1024 < n <= MAX_MESSAGE_BYTES for n in sizes.values()),sizes)
            # An ACK after reconnect proves this seat can continue authoritatively.
            self.assertTrue(guest._transport.send(_packet('action',group=guest.series_id,id='4'*24,revision=game.revision,
                action=dict(type='end'),padding=' '*8192)))
            move = next(a for a in guest.current_view['legal'] if a['type']=='reposition')
            self.assertTrue(guest.act(move))
            self.wait_for(lambda:guest.current_view['revision']==game.revision and not guest.pending)
            self.assertEqual(game.history[-1],(1,move))
            self.assertEqual(guest.current_view,game.view(1))

    def test_finished_duel_stays_inspectable_after_opponent_leaves(self):
        host, endpoint = self.start()
        with patch('wows_training.desktop.duel_room.DuelGame', side_effect=lambda **kw: DuelGame(
                seed=5, first=0, lineups=kw['lineups'], achievements=kw['achievements'],
                battle_mode='conquest', config=kw['config'])):
            guest = self.add_guest(host, endpoint)
        game = host._game
        reactions = 0
        smoke_checked = False
        dropped_result = False
        send = host._transport.send

        def lose_connection_on_last_action(peer, packet):
            nonlocal dropped_result
            if game.phase == 'finished' and packet.get('op') == 'state' and not dropped_result:
                dropped_result = True
                host._transport.disconnect(peer)
                return True
            return send(peer, packet)

        fault = patch.object(host._transport, 'send', lose_connection_on_last_action)
        fault.start()
        self.addCleanup(fault.stop)
        for _ in range(750):
            if game.phase == 'finished':
                break
            reactions += int(game.phase == 'reaction')
            self.assertEqual(guest.current_view['players'][0]['hand'], [])
            self.assertEqual(host.current_view['players'][1]['hand'], [])
            actor = (host, guest)[game.actor]
            waiting = game.revision
            action = game.bot_action()
            smoke = None
            if not smoke_checked and game.actor == 1:
                smoke = next((a for a in guest.current_view['legal'] if
                              a.get('ability') == 'smoke' and a['target'] == a['card']), None)
                if smoke:
                    action = smoke
                    card = next(c for c in guest.current_view['players'][1]['board'] if c['uid'] == smoke['card'])
                    before = next(a for a in card['abilities'] if a['key'] == 'smoke')['charges']
            self.assertTrue(actor.act(action, waiting))
            self.wait_for(lambda: guest.current_view['revision'] > waiting and not guest.pending)
            if smoke:
                card = next(c for c in guest.current_view['players'][1]['board'] if c['uid'] == smoke['card'])
                skill = next(a for a in card['abilities'] if a['key'] == 'smoke')
                self.assertEqual(skill['charges'], before - 1)
                self.assertGreater(skill['cooldown'], 0)
                self.assertIn('smoke', [status['key'] for status in card['statuses']])
                contact = next(c for c in host.current_view['players'][1]['board'] if c['lane']==card['lane'])
                self.assertTrue(contact['hidden'])
                self.assertNotIn('abilities', contact)
                smoke_checked = True
        self.assertEqual(game.phase, 'finished')
        self.assertTrue(dropped_result)
        self.assertTrue(smoke_checked)
        self.assertGreater(reactions, 0)
        self.wait_for(lambda: host.status == guest.status == 'finished')
        self.assertEqual(host.current_view['winner'], guest.current_view['winner'])
        self.assertEqual(guest.current_view['conquest'], game.conquest.view(1,game._players))
        self.assertEqual(guest.current_view['victory_reason'], game.victory_reason)
        guest.leave()
        self.assertEqual(host.status, 'finished')
        self.assertIsNotNone(host.current_view)

    def test_guest_uses_validated_fleet_and_achievements(self):
        host, endpoint = self.start('standard')
        guest = self.room()
        self.assertFalse(guest.set_deck(['tide'] * 6, ['watch', 'mines']))
        lineup = (*DEFAULT_SHIPS[:5], 'citadel')
        self.assertTrue(guest.set_deck(lineup, ['mines', 'hero'], {'citadel': {'name': '蒙大拿', 'rarity': '金'}}))
        self.assertTrue(guest.join(host.room_code, '船员', '试验口令', relay_url=endpoint))
        self.ready_both(host, guest)
        self.assertFalse(guest.set_deck())
        seat = host._game._players[1]
        catalog = [card.spec.key for card in [*seat.hand, *seat.deck]]
        self.assertEqual(catalog.count('citadel'), 1)
        self.assertIn('hero', catalog)
        self.assertNotIn('dawn', catalog)
        self.assertTrue(all(card.spec.rarity == '白' for card in [*seat.hand, *seat.deck] if card.spec.kind == 'ship'))

    def test_guest_without_earned_achievements_plays_with_18_cards(self):
        host, endpoint = self.start()
        guest = self.room()
        self.assertTrue(guest.set_deck(achievements=[]))
        self.assertTrue(guest.join(host.room_code, '演习新手', '试验口令', relay_url=endpoint))
        self.ready_both(host, guest)
        deck = [*host._game._players[1].hand, *host._game._players[1].deck]
        self.assertEqual(len(deck), 18)
        self.assertFalse(any(card.spec.kind == 'achievement' for card in deck))

    def test_configured_room_admits_complete_rosters_and_host_enforces_clock(self):
        endpoint, _ = self.relay()
        host, guest = self.room(), self.room()
        settings = dict(ship_count=8, honor_count=3, hp_percent=175, turn_seconds=30, score_target=1400)
        self.assertTrue(host.host('队长', '试验口令', relay_url=endpoint, config=settings))
        self.wait_for(lambda: host.status == 'waiting')
        self.assertTrue(guest.join(host.room_code, '队员', '试验口令', relay_url=endpoint))
        self.wait_for(lambda: guest.status == host.status == 'preparing')
        self.assertFalse(guest.submit_deck())  # A short pre-room draft does not prevent admission.
        self.assertIn('8', guest.message)
        for participant in (host,guest):
            self.assertTrue(participant.set_deck(TRAINING_SHIPS[:8]))
        self.ready_both(host,guest)
        self.assertEqual(guest.config, dict(settings,best_of=1,class_limits={}))
        self.assertTrue(guest.current_view['sector_battle'])
        self.assertEqual(guest.current_view['board_limit'], settings['ship_count'])
        for zone in guest.current_view['conquest']['sectors']['zones']:
            self.assertEqual([len(side) for side in zone['positions']], [4,4])
        self.assertEqual(guest.current_view['players'][1]['hp'], 32)
        self.assertEqual(guest.current_view['conquest']['target'], 1400)
        game = host._game
        while game.phase == 'mulligan':
            actor = host if game.actor == 0 else guest
            self.assertTrue(actor.act({'type': 'mulligan', 'cards': []}))
            self.wait_for(lambda: guest.current_view['revision'] == game.revision and not guest.pending)
        self.assertGreater(guest.current_view['turn_remaining_ms'], 25_000)
        self.assertEqual(guest.current_view['conquest']['remaining_seconds'], 1200)
        turn, revision = game.active, game.revision
        host.clock._timer.start(1)
        self.wait_for(lambda: guest.current_view['revision'] == revision + 1)
        self.assertEqual(game.active, 1 - turn)
        self.assertEqual(guest.current_view['conquest']['remaining_seconds'], 1180)

    def test_preparation_caps_are_host_authoritative_and_ready_seat_survives_reconnect(self):
        host,guest=self.room(),self.room()
        endpoint,_=self.relay()
        self.assertTrue(host.set_identity('房主缓存账号'))
        self.assertTrue(guest.set_identity('房客缓存账号'))
        self.assertTrue(host.host('昵称','秘密',relay_url=endpoint,
                                  config={'class_limits':{'DD':1},'honor_count':0}))
        self.wait_for(lambda:host.status=='waiting')
        self.assertTrue(guest.join(host.invite,'昵称','秘密'))
        self.wait_for(lambda:host.status==guest.status=='preparing')
        self.assertEqual(guest.config['class_limits'],{'DD':1})
        self.assertEqual(guest.names,['房主缓存账号','房客缓存账号'])
        self.assertEqual(host.ready,[False,False])
        self.assertIsNone(guest.current_view)
        valid=['tide','reef','cape','dawn','meridian','citadel']
        self.assertTrue(guest.set_deck(DEFAULT_SHIPS,[]))
        self.assertFalse(guest.submit_deck())
        self.assertIn('驱逐',guest.message)
        forged=_packet('ready',group=guest.series_id,id='1'*24,deck=dict(lineup=DEFAULT_SHIPS,honors=[],grades={},command_band=0))
        guest.message=''
        self.assertTrue(guest._transport.send(forged))
        self.wait_for(lambda:'驱逐' in guest.message)
        self.assertIsNone(host._game)

        self.assertTrue(guest.set_deck(valid,[]))
        self.assertTrue(guest.submit_deck())
        self.wait_for(lambda:host.ready==guest.ready==[False,True] and not guest.pending)
        self.assertTrue(host.can_prepare)
        self.assertFalse(guest.can_prepare)
        host._transport.disconnect(host._members[guest.member_id].peer)
        self.wait_for(lambda:host.status==guest.status=='reconnecting')
        self.wait_for(lambda:host.status==guest.status=='preparing')
        self.assertEqual(guest.ready,[False,True])
        self.assertIsNone(guest.current_view)
        self.assertFalse(guest.set_deck(DEFAULT_SHIPS,[]))
        self.assertTrue(host.set_deck(valid,[]))
        self.assertTrue(host.submit_deck())
        self.wait_for(lambda:host.status==guest.status=='playing')
        for player in host._game._players:
            self.assertEqual(sum(c.spec.ship_class=='DD' for c in player.hand+player.deck),1)

    def test_each_seat_supplies_its_own_cached_identity_and_avatar(self):
        from base64 import b64encode
        from wows_training.desktop.duel_avatar import SIDE, accepted_avatar, avatar_url
        endpoint, _ = self.relay()
        host, guest = self.room(), self.room()
        tiles = [b64encode(bytes(color) * SIDE**2).decode('ascii')
                 for color in ((164,72,46,255), (43,103,81,255))]
        for side, name, tile in zip((host,guest), ('亚服测试员','美服测试员'), tiles):
            self.assertTrue(side.set_deck(account_name=name, avatar=tile))
        self.assertTrue(host.host('旧房主昵称','本地缓存测试', relay_url=endpoint))
        self.wait_for(lambda: host.status=='waiting')
        self.assertTrue(guest.join(host.invite, '旧房客昵称','本地缓存测试'))
        self.ready_both(host, guest)
        for side in (host,guest):
            self.assertEqual(side.avatars, tiles)
            self.assertEqual(side.names, ['亚服测试员','美服测试员'])
        self.assertNotEqual(avatar_url(tiles[0]), avatar_url(tiles[1]))
        self.assertEqual(accepted_avatar('https://example.invalid/portrait.png'), '')
        host._transport.disconnect(host._members[guest.member_id].peer)
        self.wait_for(lambda: host.status==guest.status=='reconnecting')
        self.wait_for(lambda: host.status==guest.status=='playing')
        self.assertEqual(guest.avatars, tiles)

    def test_client_versions_must_match_for_players_and_spectators(self):
        host, endpoint = self.start()
        guest = self.room()
        original = RelayClient.send
        local_version = guest._client_version
        outbound = []

        def record(client, payload):
            outbound.append(payload['op'])
            return original(client, payload)

        with patch.object(RelayClient, 'send', record), patch.object(guest, '_client_version', '0.40.1'):
            self.assertTrue(guest.join(host.room_code, '旧版本玩家', '试验口令', relay_url=endpoint))
            self.wait_for(lambda: guest.status == 'idle')
            self.assertIn(f'房主 {local_version}，本机 0.40.1', guest.message)
            self.assertNotIn('hello', outbound)

        def send_old(client, payload):
            if payload['op'] == 'hello':
                payload = dict(payload, version='0.40.1')
            return original(client, payload)

        with patch.object(RelayClient, 'send', send_old):
            self.assertTrue(guest.join(host.room_code, '旧版本观众', '试验口令', relay_url=endpoint, spectate=True))
            self.wait_for(lambda: guest.status == 'idle')
            self.assertIn(f'房主 {local_version}，来宾 0.40.1', guest.message)
        self.assertEqual(len(host.members), 1)
        self.assertTrue(guest.join(host.room_code, '同版本观众', '试验口令', relay_url=endpoint, spectate=True))
        self.wait_for(lambda: guest.status == 'preparing')
        self.assertTrue(guest.is_observer)

    def test_default_room_maps_both_accounts_private_grades_and_command_limits(self):
        host_power, guest_power = 97_156, 31_237
        host, endpoint = self.start(loadout={'cape': {'name': '马赛', 'rarity': '金'}}, account_power=host_power)
        self.assertEqual(host.ruleset,'career')
        guest = self.room()
        original = RelayClient.send
        outbound = []

        def record(client, payload):
            outbound.append(payload)
            return original(client, payload)

        with patch.object(RelayClient, 'send', record):
            server_send = RelayServer.send

            def older_rules(server, peer, payload):
                if payload['op'] == 'challenge':
                    payload = dict(payload, rules=RULES_VERSION + '-old')
                return server_send(server, peer, payload)

            with patch.object(RelayServer, 'send', older_rules):
                self.assertTrue(guest.join(host.invite, '水手', '试验口令', ruleset='career'))
                self.wait_for(lambda: guest.status == 'idle')
                self.assertIn('版本', guest.message)
            self.assertFalse(any(p['op'] == 'hello' for p in outbound))
            self.assertTrue(guest.join(host.room_code, '水手', '试验口令', relay_url=endpoint,ruleset='standard'))
            self.wait_for(lambda: guest.status == 'idle')
            self.assertIn('好友舰历约战', guest.message)
            self.assertFalse(any(p['op'] == 'hello' for p in outbound))

            loadout = {
                'tide': {'name': '仅本地显示的译名', 'ship_id': CATALOG['tide'].ship_id, 'rarity': '红'},
                'citadel': {'name': '蒙大拿', 'rarity': '金'},  # Absent from the guest's lineup.
            }
            self.assertTrue(guest.set_deck(loadout=loadout, account_power=guest_power))
            self.assertTrue(guest.join(host.invite, '水手', '试验口令'))
            self.ready_both(host, guest)
            self.assertEqual(guest.ruleset,'career')
            hello = next(p for p in outbound if p['op'] == 'hello')
            deck=next(p['deck'] for p in outbound if p['op']=='ready')
            self.assertFalse(hello.keys() & {'grades','command_band','honors','lineup'})
            self.assertEqual(deck['grades'], {'tide': '红'})
            self.assertEqual(deck['command_band'], command_power_band(guest_power))
            self.assertNotIn(str(guest_power), str(deck))
            self.assertNotEqual(command_limits(host_power), command_limits(guest_power))
            self.assertEqual([(p['opening_command'], p['command_cap']) for p in guest.current_view['players']],
                             [command_limits(host_power), command_limits(guest_power)])
            self.assertEqual([(p['opening_command'], p['command_cap']) for p in host.current_view['players']],
                             [(9,13),(8,12)])
            self.assertNotIn('仅本地显示的译名', str(deck))
            self.assertNotIn(CATALOG['tide'].ship_id, str(deck))
            for seat, key, grade, boost in [(0, 'cape', '金', (2, 2)), (1, 'tide', '红', (2, 3))]:
                player = host._game._players[seat]
                ships = [c.spec for c in [*player.hand, *player.deck] if c.spec.key == key]
                self.assertEqual(len(ships), 1)
                for card in ships:
                    self.assertEqual((card.rarity, card.name), (grade, CATALOG[key].name))
                    self.assertEqual((card.attack, card.hp), (CATALOG[key].attack + boost[0], CATALOG[key].hp + boost[1]))
            original_view = guest.current_view
            host._transport.disconnect(host._members[guest.member_id].peer)
            self.wait_for(lambda: host.status == guest.status == 'reconnecting')
            self.wait_for(lambda: host.status == guest.status == 'playing')
            self.assertEqual(guest.current_view, original_view)
            resume = next(p for p in outbound if 'resume' in p)
            self.assertEqual(set(resume), {'type', 'op', 'version', 'rules', 'ruleset', 'resume'})
            self.assertEqual(resume['version'], guest._client_version)

        supplied = [[], []]
        game = host._game
        for _ in range(12):  # Two opening hands, then five real supplies per commander.
            seat = game.actor
            if game.phase == 'mulligan':
                action = dict(type='mulligan', cards=[])
            else:
                player = guest.current_view['players'][seat]
                self.assertEqual(player['energy'], player['max_energy'])
                supplied[seat].append(player['energy'])
                action = dict(type='end')
            revision = game.revision
            self.assertTrue((host,guest)[seat].act(action))
            self.wait_for(lambda: guest.current_view['revision'] == revision+1 and not guest.pending)
        self.assertEqual(supplied, [[9,10,11,12,13], [8,10,11,12,12]])

    def test_career_room_rejects_peer_authored_combat_numbers(self):
        host, endpoint = self.start('career')
        guest = self.room()
        self.assertTrue(guest.join(host.room_code,'来宾','试验口令',ruleset='career',relay_url=endpoint))
        self.wait_for(lambda: guest.status==host.status=='preparing')
        self.assertTrue(host.submit_deck())
        self.wait_for(lambda:guest.ready==[True,False])
        deck=dict(lineup=DEFAULT_SHIPS,honors=[],grades={'cape':{'rarity':'红','attack':999}},command_band=0)
        self.assertTrue(guest._transport.send(_packet('ready',group=guest.series_id,id='1'*24,deck=deck)))
        self.wait_for(lambda:'稀有度' in guest.message)
        self.assertEqual(host.ready,[True,False])
        self.assertIsNone(host._game)
        self.assertTrue(guest.submit_deck())
        self.wait_for(lambda:guest.status==host.status=='playing')

    def test_standard_room_uses_base_command_and_rejects_injected_career_band(self):
        host, _ = self.start('standard', account_power=97_156)
        guest = self.room()
        self.assertTrue(guest.join(host.invite,'来宾','试验口令'))
        self.wait_for(lambda:guest.status=='preparing')
        self.assertTrue(guest.set_deck(account_power=97_156))
        self.assertTrue(guest._transport.send(_packet('ready',group=guest.series_id,id='2'*24,
                deck=dict(lineup=DEFAULT_SHIPS,honors=[],command_band=90000))))
        self.wait_for(lambda:'无效字段' in guest.message)
        self.ready_both(host,guest)
        self.assertEqual([(p['opening_command'],p['command_cap']) for p in guest.current_view['players']],
                         [command_limits(None),command_limits(None)])

    def test_career_room_rejects_noncanonical_command_bands(self):
        host, _ = self.start('career')
        guest = self.room()
        self.assertTrue(guest.join(host.invite,'来宾','试验口令'))
        self.wait_for(lambda:guest.status=='preparing')
        self.assertEqual(guest.ruleset,'career')
        for i,invalid in enumerate((True,100000,-1,'40000')):
            with self.subTest(band=invalid):
                guest.message=''
                self.assertTrue(guest._transport.send(_packet('ready',group=guest.series_id,id=str(i)*24,
                    deck=dict(lineup=DEFAULT_SHIPS,honors=[],grades={},command_band=invalid))))
                self.wait_for(lambda:'战力档位无效' in guest.message)
                self.assertIsNone(host._game)

    def test_lobby_exposes_room_code_entry_and_stays_closed_during_game(self):
        host, endpoint = self.start()
        guest = self.room()
        dialog = DuelLobby(guest)
        self.addCleanup(dialog.close)
        dialog.show()
        dialog.tabs.setCurrentIndex(1)
        dialog.server.setText(endpoint)
        dialog.name.setText('水手')
        dialog.target.setText(host.room_code)
        dialog.password.setText('试验口令')
        self.assertTrue(dialog.submit.isEnabled())
        dialog.submit.click()
        self.ready_both(host,guest)
        self.wait_for(lambda: guest.status == 'playing' and not dialog.isVisible())
        self.assertEqual(guest.names[1], '水手')
