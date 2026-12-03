import math
import unittest

from test_duel_equipment import ability, battlefield
from wows_training.duel_combat_metadata import COMBAT_PROFILES
from wows_training.duel_engine import CATALOG, _Card, _ship_override, catalog
from wows_training.duel_fleet_catalog import HULLS
from wows_training.duel_match import reload_turns


class FirepowerTests(unittest.TestCase):
    def test_entire_roster_matches_native_batteries_and_has_no_unfitted_gunnery(self):
        for key, hull in HULLS.items():
            with self.subTest(ship=hull['name']):
                native = COMBAT_PROFILES[hull['ship_id']]
                batteries = native.get('batteries', {})
                out = _Card(key, CATALOG[key], hull['hp'], ready=True).view()
                self.assertEqual(out['combat_profile']['batteries'], batteries)
                if native['main_gun_status'] == 'verified':
                    self.assertTrue(batteries)
                    for ammo in batteries.values():
                        self.assertGreater(ammo['barrels'], 0)
                        self.assertAlmostEqual(ammo['dpm'], ammo['salvo_alpha'] * 60 / native['reload_s'], delta=.06)
                    dpm = max(ammo['dpm'] for ammo in batteries.values())
                    rating = min(8, max(1, math.floor(dpm / 80000 + .5)))
                    self.assertEqual(out['attack'], rating)
                    self.assertEqual(out['combat_profile']['salvo_power'], rating * reload_turns(native['reload_s']))
                else:
                    self.assertFalse(batteries)
                    self.assertEqual(out['attack'], 0)
                    self.assertFalse(out['ready'])

    def test_pinned_harugumo_and_yamato_exchange_dpm_for_their_own_cadence(self):
        for key, barrels, full_salvo, dpm, rating, shot in (
            ('foam',10,17000,340000,4,4), ('dawn',9,133200,266400,3,6),
        ):
            card = _Card(key, CATALOG[key], CATALOG[key].hp)
            ap = card.combat_profile['batteries']['AP']
            self.assertEqual((ap['barrels'],ap['salvo_alpha'],ap['dpm']), (barrels,full_salvo,dpm))
            self.assertEqual((card.attack,card.salvo_power), (rating,shot))
            graded = _ship_override(key, dict(name=card.spec.name, rarity='红'))
            elite = _Card(key, graded, graded.hp)
            self.assertEqual((elite.attack,elite.salvo_power), (rating+2,shot+2))
            elite.equipment.signature_attack = 1
            self.assertEqual((elite.attack,elite.retaliation), (rating+3,shot+3))

    def test_carrier_grade_applies_to_real_aircraft_and_archive_matches_live_card(self):
        key = 'ship_4179605488'  # Midway
        loadout = {key: dict(name=CATALOG[key].name, rarity='红')}
        card = next(c for c in catalog(loadout) if c['key'] == key)
        self.assertEqual((card['attack'],card['combat_profile']['ordnance_bonus']), (0,2))
        game, blue, red = battlefield((key,), ('dusk',))
        carrier, target = blue[key], red['dusk']
        carrier.spec = _ship_override(key, loadout[key])
        carrier.equipment.signature_attack = 2
        self.assertFalse(any(a['type']=='attack' and a['card']==carrier.uid for a in game.legal_actions(0)))
        self.assertEqual(carrier.retaliation, 0)
        launch = next(a for a in carrier.view()['abilities']
                      if a['effect']=='squadron' and carrier.equipment.hangar.groups[a['squadron']]['kind']=='Dive')
        before = target.hp
        ability(game, carrier, launch['key'], target)
        self.assertEqual(before-target.hp, 4)
