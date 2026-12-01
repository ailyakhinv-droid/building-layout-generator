"""Тесты поддержки сложных участков (MultiPolygon) и интеграции баланса территории в ТЭП."""

from __future__ import annotations

import unittest
from shapely.geometry import LineString, MultiPolygon, Polygon

from src.models.site import Site
from src.core.buildable_area import compute_buildable_area
from src.core.placement import PlacementEngine, PlacementConfig
from src.models.tep import TEP
from dashboard_prototype.generator_service import get_config, get_library


class TestMultiPolygonAndTEPBalance(unittest.TestCase):
    """Тестирование сохранения всех кластеров MultiPolygon и расчета баланса территории."""

    @classmethod
    def setUpClass(cls):
        cls.config = get_config()
        cls.library = get_library()

    def test_multipolygon_preservation_with_zouit_corridor(self):
        """Проверка: ЗОУИТ/сервитут разделяет участок на 2 части, обе сохраняются и застраиваются."""
        # Участок 260 x 140 м
        site_poly = Polygon([(0, 0), (260, 0), (260, 140), (0, 140)])
        # Полоса ЗОУИТ (газопровод/ЛЭП) шириной 20 м прямо по центру (X от 110 до 130 м)
        zouit_corridor = Polygon([(110, -10), (130, -10), (130, 150), (110, 150)])

        site = Site(boundary=site_poly, zouit_polygons=[zouit_corridor])
        ba = compute_buildable_area(site, self.config)

        # 1. Зона застройки должна быть MultiPolygon из двух независимых кластеров
        self.assertIsInstance(ba, MultiPolygon, "Зона застройки должна быть MultiPolygon")
        self.assertEqual(len(ba.geoms), 2, "Должно быть ровно 2 кластера допустимой застройки")

        left_cluster = min(ba.geoms, key=lambda g: g.centroid.x)
        right_cluster = max(ba.geoms, key=lambda g: g.centroid.x)

        self.assertGreater(left_cluster.area, 8000, "Левый кластер должен иметь достаточную площадь")
        self.assertGreater(right_cluster.area, 8000, "Правый кластер должен иметь достаточную площадь")

        # 2. PlacementEngine должен разместить здания в ОБОИХ кластерах
        engine = PlacementEngine(site, self.library, self.config)
        p_cfg = PlacementConfig(target_floors=10, typology="AUTO")
        buildings = engine.generate(p_cfg)

        self.assertGreater(len(buildings), 1, "Должно быть размещено несколько зданий")

        left_buildings = [b for b in buildings if b.footprint.centroid.x < 110]
        right_buildings = [b for b in buildings if b.footprint.centroid.x > 130]

        self.assertGreater(len(left_buildings), 0, "Здания должны быть размещены в левом кластере")
        self.assertGreater(len(right_buildings), 0, "Здания должны быть размещены в правом кластере")

        # Ни одно здание не должно попадать в коридор ЗОУИТ
        for b in buildings:
            self.assertFalse(b.footprint.intersects(zouit_corridor.buffer(-0.1)), "Здание не должно пересекать ЗОУИТ")

    def test_tep_territory_balance_integration(self):
        """Проверка: Расчет ТЭП использует градостроительный баланс территории (СП 42 / СП 4)."""
        site_poly = Polygon([(0, 0), (200, 0), (200, 150), (0, 150)])
        site = Site(boundary=site_poly)
        compute_buildable_area(site, self.config)

        engine = PlacementEngine(site, self.library, self.config)
        p_cfg = PlacementConfig(target_floors=10, typology="AUTO")
        buildings = engine.generate(p_cfg)

        tep = TEP.from_placement(site, buildings, self.config)

        # 1. Объект territory_balance должен быть рассчитан и прикреплен к TEP
        self.assertIsNotNone(tep.territory_balance, "territory_balance должен быть заполнен в TEP")
        tb = tep.territory_balance

        # 2. Проезды и площадки должны быть реалистичными и неотрицательными
        self.assertGreater(tb.driveways_area, 0, "Площадь проездов должна быть > 0")
        self.assertGreater(tb.playgrounds.total, 0, "Площадь дворовых площадок должна быть > 0")

        # 3. Реальное озеленение на грунте должно исключать проезды и площадки
        self.assertLess(tb.green_ratio, 0.70, "Доля озеленения на грунте должна быть реалистичной (< 70%)")
        self.assertGreater(tep.green_area, 0, "Площадь озеленения должна быть > 0")

        # 4. to_dict() должен содержать расширенные показатели баланса
        tep_dict = tep.to_dict()
        self.assertIn("Проезды и тротуары, м²", tep_dict)
        self.assertIn("Дворовые площадки, м²", tep_dict)
        self.assertIn("Озеленение на грунте, м²", tep_dict)


if __name__ == "__main__":
    unittest.main()
