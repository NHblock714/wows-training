import json
from pathlib import Path
import unittest

from wows_training.duel_equipment import ABILITIES, Equipment
from wows_training.duel_engine import CATALOG, catalog
from wows_training.duel_fleet_catalog import CONDITIONS, EFFECTS, HULLS, duel_smoke_variant
from wows_training.duel_match import reload_turns
from wows_training.duel_timed import GEAR


ROOT = Path(__file__).resolve().parents[1]


class FleetCatalogTests(unittest.TestCase):
    def test_all_conventional_weapon_entries_show_reload_instead_of_finite_stock(self):
        weapons = {'torpedo', 'secondary', 'asw', 'sonar_ping'}
        for card in catalog():
            for a in card.get('abilities', ()):
                with self.subTest(card=card['name'], ability=a['key']):
                    self.assertEqual(bool(a.get('weapon')), a['key'] in weapons)
                    if a['key'] in weapons:
                        self.assertTrue(a['unlimited'] and a['reusable'])
                        self.assertEqual((a['charges'], a['max_charges']), (None, None))
                        self.assertGreater(a['reload_seconds'], 0)
                        self.assertEqual((a['cooldown_unit'], a['cooldown_turns']),
                                         ('action_turn', reload_turns(a['reload_seconds'])))

    def test_catalog_matches_both_sources_by_numeric_id(self):
        encyclopedia = json.loads((ROOT/'career_data/encyclopedia.json').read_text('utf8'))
        source = json.loads((ROOT/'src/wows_training/duel_shell_metadata.json').read_text('utf8'))
        version = source['version']
        profile = ROOT/'ordinary_profiles'/f'ship_traits-{version}.json'
        native_ships = json.loads(profile.read_text('utf8'))['ships']
        build = json.loads((ROOT/'ordinary_profiles'/f'ship_builds-{version}.json').read_text('utf8'))['ships']
        excluded = {k for k,v in build.items()
                    if any(s.startswith(('[','［')) and s.endswith((']','］')) for s in
                           ((v.get('display_name') or '').strip(), encyclopedia.get(k,{}).get('name','').strip()))}
        events = {k for k,v in native_ships.items() if v.get('tier') == 10 and v.get('nation') == 'Events'}
        excluded.update(events)
        self.assertEqual(len(events), 42)
        local = {k for k,v in native_ships.items() if v.get('tier') == 10}
        public = {k for k,v in encyclopedia.items() if v.get('tier') == 10}
        identities = {r['ship_id'] for r in HULLS.values()}
        self.assertEqual(identities, (local | public) - excluded)
        self.assertNotIn('3335501808', identities)  # [中途岛]
        self.assertIn('4179605488', identities)    # 中途岛
        self.assertEqual(len(identities), len(HULLS))
        self.assertEqual({r['ship_id'] for r in HULLS.values() if r['source_status']=='public_encyclopedia'},
                         public - excluded)

    def test_every_independent_design_has_a_distinct_usable_signature(self):
        signatures, names=set(), set()
        for key,row in HULLS.items():
            sig=row['signature']
            self.assertRegex(sig['name'], r'^[\u4e00-\u9fff]{4}$', row['ship_index'])
            self.assertIn(sig['condition'], CONDITIONS)
            self.assertIn(sig['effect'], EFFECTS)
            self.assertTrue(set(row['abilities']) - {'squadron', 'combat_instruction'} <= set(ABILITIES) | set(GEAR))
            if 'squadron' in row['abilities']:
                self.assertTrue(Equipment(key).hangar, row['ship_index'])
            if 'torpedo_reload' in row['abilities']:
                self.assertIn('torpedo', row['abilities'])
            if sig['effect']=='resupply':
                self.assertTrue(row['abilities'], key)
            self.assertGreaterEqual(sig['cost'], 1)
            self.assertLessEqual(sig['cost'], 3)
            if key == row['base_key']:
                mechanics=tuple(sig[k] for k in ('condition','effect','amount','cost'))
                self.assertNotIn(mechanics, signatures, key)
                self.assertNotIn(sig['name'], names)
                names.add(sig['name'])
                signatures.add(mechanics)
            else:
                base=HULLS[row['base_key']]
                self.assertNotEqual(row['ship_id'], base['ship_id'])
                self.assertEqual(base['base_key'], base['key'])
                for field in ('signature','traits','abilities','attack','hp','cost'):
                    self.assertEqual(row[field], base[field], (key, field))

    def test_same_model_with_different_native_equipment_is_independent(self):
        by_index = {r['ship_index']:r for r in HULLS.values()}
        self.assertEqual(by_index['PFSD810']['base_key'], 'wake')  # CLR
        self.assertEqual(by_index['PFSD820']['base_key'], by_index['PFSD820']['key'])  # TE
        self.assertEqual(by_index['PJSC810']['base_key'], by_index['PJSC810']['key'])  # 藏王P，无原舰反潜模块
        self.assertEqual(by_index['PGSC920']['base_key'], by_index['PGSC720']['key'])
        self.assertNotEqual(by_index['PGSC920']['ship_id'], by_index['PGSC720']['ship_id'])

    def test_every_hull_uses_supported_armaments_distinct_slots_and_client_stats(self):
        source = json.loads((ROOT/'src/wows_training/duel_hull_metadata.json').read_text('utf8'))
        raw = ROOT/'src/wows_training/desktop/duel_web/native_equipment.json'
        slots_by_id = json.loads(raw.read_text('utf8'))['ships']
        slot_types = {
            'radar':'rls', 'hydro':'sonar', 'torpedo_reload':'torpedoReloader',
            'gun_reload':'artilleryBoosters', 'engine_boost':'speedBoosters', 'repair_party':'regenCrew',
            'hull_dcp':'crashCrew', 'hull_fighter':'fighter',
            'hydrophone':'hydrophone', 'sub_surveillance':'submarineLocator',
            'smoke':'smokeGenerator', 'fuel_smoke':'smokeGenerator',
            'creeping_smoke':'smokeGenerator', 'short_smoke':'smokeGenerator',
        }
        mounted = {'torpedo','asw','secondary','flight','burst','sonar_ping'}
        for key, hull in HULLS.items():
            idx = hull['ship_index']
            native = source[idx]
            self.assertEqual('periscope' in hull['abilities'], native['ship_class'] == 'SS', idx)
            self.assertEqual('sub_surveillance' in hull['abilities'], 'submarineLocator' in native['native_abilities'], idx)
            self.assertEqual('hydrophone' in hull['abilities'], 'hydrophone' in native['native_abilities'], idx)
            self.assertGreater(native['hp_native'], 0, idx)
            self.assertEqual((hull['cost'], hull['attack'], hull['hp']),
                             (CATALOG[key].cost, CATALOG[key].attack, CATALOG[key].hp), idx)
            self.assertTrue(1 <= hull['cost'] <= 7 and 0 <= hull['attack'] <= 8 and 1 <= hull['hp'] <= 8, idx)
            self.assertLessEqual(mounted.intersection(hull['abilities']), set(native['weapon_types']), idx)
            slots = {choice['type']: (slot['slot'], choice) for slot in slots_by_id[hull['ship_id']]
                     for choice in slot['choices']}
            occupied = set()
            for gear in hull['abilities']:
                if gear not in slot_types:
                    continue
                slot_type = slot_types[gear]
                if slot_type == 'fighter' and slot_type not in slots:
                    slot_type = 'autoFighter'
                self.assertIn(slot_type, slots, (idx, gear))
                slot, choice = slots[slot_type]
                self.assertNotIn(slot, occupied, (idx, gear))
                occupied.add(slot)
                if slot_type == 'smokeGenerator':
                    expected = duel_smoke_variant(native['native_titles'].get(slot_type), choice['variant'])
                    self.assertEqual(gear, expected, idx)

    def test_reviewed_alternate_modules_and_smoke_titles_change_play(self):
        by_index = {r['ship_index']:r for r in HULLS.values()}
        self.assertEqual(by_index['PGSB110']['attack'], 4)  # 按原装炮组弹药与装填换算 DPM
        self.assertIn('torpedo', by_index['PJSD012']['abilities'])
        self.assertIn('torpedo', by_index['PFSS710']['abilities'])
        self.assertIn('fuel_smoke', by_index['PJSD710']['abilities'])  # 冬月仍可选鱼雷装填
        self.assertIn('torpedo_reload', by_index['PJSD710']['abilities'])
        self.assertIn('creeping_smoke', by_index['PUSC710']['abilities'])
        self.assertIn('short_smoke', by_index['PWSC710']['abilities'])
        self.assertIn('burst', by_index['PASB710']['abilities'])
        self.assertIn('burst', by_index['PASD710']['abilities'])
        self.assertNotIn('burst', by_index['PZSC710']['abilities'])
        self.assertNotIn('PXSS207', by_index)  # Event-only submarine.

    def test_carrier_editions_match_selected_aircraft_and_airborne_loadouts(self):
        groups = json.loads((ROOT/'src/wows_training/duel_squadron_metadata.json').read_text('utf8'))['ships']
        def layout(ship_id):
            return [(row['type'], row['index'], row['slots']) for row in groups[ship_id] if row['selected']]
        for row in HULLS.values():
            if row['ship_class']=='CV' and row['base_key']!=row['key']:
                self.assertEqual(layout(row['ship_id']),layout(row['base_ship_id']),row['ship_index'])
        trial = next(r for r in HULLS.values() if r['ship_index']=='PASA910')
        self.assertEqual(trial['base_key'],trial['key'])
        self.assertNotEqual(layout(trial['ship_id']),layout('4273977328'))
