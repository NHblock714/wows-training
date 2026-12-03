import hashlib
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from wows_training import tactical_map_catalog as catalog
from wows_training.ordinary_replay import CURRENT, OLD, extra_map_record, map_labels


class TacticalMapCatalogTests(TestCase):
    def test_scene_denominators_and_distinct_ocean_resources(self):
        snapshot = catalog.load_map_catalog()
        maps = {row.map_id: row for row in snapshot.maps}
        archive = [m for m in maps.values() if m.client_version == OLD]
        self.assertEqual((snapshot.client_version, snapshot.inventory_version, snapshot.index_count),
                         (CURRENT, catalog.INVENTORY_BUILD, 235))
        self.assertEqual((len(snapshot.maps), len(maps)), (93, 93))
        self.assertEqual(sum(m.has_art for m in maps.values()), 57)
        self.assertEqual([m.map_id for m in maps.values() if m.preview_only and m.client_version != OLD], ["Dock_ocean"])
        self.assertEqual({m.map_id for m in archive},
                         {"e02_Halloween_2017", "e04_Halloween_2018", "e09_Halloween_2019", "e14_ModernEra"})
        self.assertTrue(all(m.preview_only and not m.has_art for m in archive))
        self.assertEqual(maps["00_CO_ocean"].bounds, (-600, 600, -600, 600))
        self.assertEqual(maps["Dock_ocean"].category_label, "港口配置场景")
        self.assertIsNone(maps["Dock_ocean"].bounds)
        self.assertEqual(maps["s01_NavalBase"].category_label, "行动关联地图")
        self.assertEqual(maps["20_NE_two_brothers"].label_en, "Two Brothers")
        self.assertFalse(maps["Shipyard_Marlborough"].has_minimap_pair)
        raid = maps["57_RioDeJaneiro"]
        self.assertEqual((raid.client_version, raid.label, raid.label_en, raid.has_minimap_pair, raid.has_art),
                         (catalog.INVENTORY_BUILD, "掠夺者海湾", "Raider's Bay", True, False))
        self.assertEqual(map_labels()[raid.map_id], raid.label)
        self.assertNotIn(raid, catalog.training_map_pool(snapshot))

    def test_art_layer_order_and_missing_or_unregistered_maps(self):
        map_id = "20_NE_two_brothers"
        water, land = catalog.read_map_art(map_id)
        expected = extra_map_record(map_id, CURRENT)["source_hashes"]
        self.assertEqual(hashlib.sha256(water).hexdigest(), expected["map_water"])
        self.assertEqual(hashlib.sha256(land).hexdigest(), expected["map_minimap"])
        for unavailable in ("Dock_ocean", "Dock", "../../maps-15.10.json"):
            with self.subTest(map_id=unavailable), self.assertRaises(ValueError):
                catalog.read_map_art(unavailable)

    def test_every_native_minimap_pair_has_usable_source_pngs(self):
        for entry in catalog.load_map_catalog().maps:
            with self.subTest(map_id=entry.map_id):
                if entry.has_art or entry.preview_only:
                    self.assertTrue(entry.has_minimap_pair)
                    read = catalog.read_map_preview if entry.preview_only else catalog.read_map_art
                    for layer in read(entry.map_id):
                        self.assertTrue(layer.startswith(b'\x89PNG\r\n\x1a\n'))

    def test_native_modes_keep_exact_names_and_do_not_imply_capture_geometry(self):
        native_modes = catalog.load_native_map_modes()
        self.assertEqual((len(native_modes), sum(map(len, native_modes.values()))), (44, 106))
        self.assertEqual({m.label for m in native_modes["08_NE_passage"]},
                         {"非对称战斗 — 标准", "非对称战斗 — 统治"})
        self.assertTrue(any(m.sandbox for m in native_modes["10_NE_big_race"]))
        self.assertNotIn("Dock_ocean", native_modes)
        self.assertEqual(native_modes["57_RioDeJaneiro"], (
            catalog.NativeMapMode("非对称战斗 — 统治", "asymm_3point_coop", False),
        ))
        self.assertNotIn("57_RioDeJaneiro", catalog.load_native_map_modes(CURRENT))

    def test_corrupt_local_layer_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            field = "map_water"
            record = catalog._registered_maps()["20_NE_two_brothers"]
            path = root / record["source_paths"][field]
            path.parent.mkdir(parents=True)
            path.write_bytes(b"not a registered layer")
            with patch.object(catalog, "_root", return_value=root), self.assertRaisesRegex(ValueError, "校验失败"):
                catalog.read_map_art("20_NE_two_brothers")
