"""Интеграционные тесты для сквозного пайплайна Стандарта ДОМ.РФ."""

import unittest
from shapely.geometry import box

from src.models.site import Site
from src.core.placement import PlacementEngine, PlacementConfig
from dashboard_prototype.generator_service import (
    get_config,
    get_library,
    run_pipeline,
)


class TestDomRfPipeline(unittest.TestCase):
    """Сквозные интеграционные тесты применения Стандарта ДОМ.РФ."""

    def setUp(self):
        self.site = Site(boundary=box(0, 0, 200, 150))
        self.site.buildable_area = box(10, 10, 190, 140)
        self.library = get_library()
        self.config = get_config()

    def test_placement_legacy_mode_unchanged(self):
        """Проверка обратной совместимости: без флагов ДОМ.РФ алгоритм работает штатно."""
        p_cfg = PlacementConfig(
            target_floors=10,
            typology="LINEAR",
            dom_rf_preset=None,
        )
        engine = PlacementEngine(self.site, self.library, self.config)
        buildings = engine.generate(p_cfg)
        self.assertGreater(len(buildings), 0)

    def test_placement_dom_rf_medium_rise_limits_facades(self):
        """Проверка применения модели ДОМ.РФ: длина фасадов не превышает 80 м."""
        p_cfg = PlacementConfig(
            target_floors=8,
            typology="LINEAR",
            dom_rf_preset="medium_rise",
        )
        engine = PlacementEngine(self.site, self.library, self.config)
        buildings = engine.generate(p_cfg)
        self.assertGreater(len(buildings), 0)

        for b in buildings:
            # Длина каждого корпуса должна быть ограничена 80 м (+ допуск)
            bounds = b.footprint.bounds
            w = bounds[2] - bounds[0]
            d = bounds[3] - bounds[1]
            max_dim = max(w, d)
            self.assertLessEqual(max_dim, 85.0)

    def test_run_pipeline_contains_dom_rf_audit(self):
        """Проверка включения аудита ДОМ.РФ в итоговый словарь расчета генератора."""
        params = {
            "site_mode": "concept",
            "concept_width": 180,
            "concept_depth": 140,
            "target_floors": 8,
            "typology": "LINEAR",
            "dom_rf_preset": "medium_rise",
            "enable_insolation": False,
        }
        res = run_pipeline(params)
        self.assertIn("dom_rf_audit", res)
        self.assertIsNotNone(res["dom_rf_audit"])
        audit = res["dom_rf_audit"]
        self.assertEqual(audit["model_id"], "medium_rise")
        self.assertIn("score_percent", audit)
        self.assertGreater(audit["score_percent"], 0.0)


if __name__ == "__main__":
    unittest.main()
