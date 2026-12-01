"""Тесты преемственности градостроительных режимов (ДОМ.РФ, лимиты фасада, высотность, парковки)
для всех трех вариантов генерации застройки (Вариант 1, Вариант 2, Вариант 3).
"""

import unittest
import math

from dashboard_prototype.generator_service import run_pipeline, _LAST_STATE


class TestVariantsModes(unittest.TestCase):
    """Проверка применения градостроительных режимов во всех трех генерируемых вариантах."""

    def test_dom_rf_medium_rise_applied_to_all_three_variants(self):
        """Проверка: при dom_rf_preset='medium_rise' все 3 варианта получают аудит и лимит фасадов <= 80 м."""
        params = {
            "site_mode": "concept",
            "concept_width": 260,
            "concept_depth": 180,
            "target_floors": 14,
            "typology": "LINEAR",
            "max_sections": 10,
            "dom_rf_preset": "medium_rise",
            "enforce_facade_limits": True,
            "enable_insolation": False,
        }

        res = run_pipeline(params)
        variants = res.get("variants") or []
        self.assertEqual(len(variants), 3, "Должно быть сгенерировано ровно 3 варианта застройки")

        for idx, var in enumerate(variants):
            var_id = var.get("variant_id", f"var_{idx + 1}")

            # а) Наличие dom_rf_audit в корне варианта и внутри tep
            self.assertIn("dom_rf_audit", var, f"{var_id} должен содержать dom_rf_audit в корне")
            self.assertIsNotNone(var["dom_rf_audit"], f"{var_id} dom_rf_audit не должен быть None")

            tep_dict = var.get("tep", {})
            self.assertIn("dom_rf_audit", tep_dict, f"{var_id} должен содержать dom_rf_audit в tep")
            self.assertIsNotNone(tep_dict["dom_rf_audit"], f"{var_id} tep.dom_rf_audit не должен быть None")

            audit = var["dom_rf_audit"]
            self.assertEqual(audit["model_id"], "medium_rise", f"{var_id} model_id должен быть 'medium_rise'")
            self.assertIn("quality_index_percent", audit, f"{var_id} должен содержать quality_index_percent")
            self.assertGreater(audit["quality_index_percent"], 0.0, f"{var_id} Индекс качества среды должен быть > 0")

            # б) Лимит длины непрерывного фасада <= 80 м (+ 5% допуск)
            self.assertLessEqual(
                audit["max_facade_length_m"],
                85.0,
                f"{var_id} максимальная длина фасада ({audit['max_facade_length_m']:.1f} м) превышает 80 м (+допуск)",
            )
            self.assertTrue(
                audit["is_facade_length_compliant"],
                f"{var_id} должен соблюдать норматив длины фасада ДОМ.РФ",
            )

        # Проверяем фактические объекты корпусов из кеша вариантов
        cache = _LAST_STATE.get("_variants_cache", [])
        self.assertEqual(len(cache), 3)
        for idx, item in enumerate(cache):
            b_list = item["buildings"]
            self.assertGreater(len(b_list), 0, f"Вариант {idx + 1} должен содержать здания")
            for b_idx, b in enumerate(b_list):
                bounds = b.footprint.bounds
                w = bounds[2] - bounds[0]
                d = bounds[3] - bounds[1]
                max_dim = max(w, d)
                self.assertLessEqual(
                    max_dim,
                    85.0,
                    f"Вариант {idx + 1}, корпус {b_idx + 1}: длина {max_dim:.1f} м превышает лимит 80 м (+допуск)",
                )

    def test_dom_rf_mode_changes_variant2_and_variant3_geometry(self):
        """Проверка: параметры режима ДОМ.РФ реально влияют на генерацию Варианта 2 и Варианта 3."""
        # 1. Запуск БЕЗ режима ДОМ.РФ (длинные здания разрешены)
        params_legacy = {
            "site_mode": "concept",
            "concept_width": 260,
            "concept_depth": 180,
            "target_floors": 14,
            "typology": "U_SHAPE",
            "max_sections": 10,
            "dom_rf_preset": None,
            "enforce_facade_limits": False,
            "enable_insolation": False,
        }
        res_legacy = run_pipeline(params_legacy)
        v2_legacy_audit = res_legacy["variants"][1].get("dom_rf_audit")

        # 2. Запуск С режимом ДОМ.РФ (лимит фасадов 80 м)
        params_dom_rf = {
            "site_mode": "concept",
            "concept_width": 260,
            "concept_depth": 180,
            "target_floors": 14,
            "typology": "U_SHAPE",
            "max_sections": 10,
            "dom_rf_preset": "medium_rise",
            "enforce_facade_limits": True,
            "enable_insolation": False,
        }
        res_dom_rf = run_pipeline(params_dom_rf)
        v2_dom_rf_audit = res_dom_rf["variants"][1].get("dom_rf_audit")
        v3_dom_rf_audit = res_dom_rf["variants"][2].get("dom_rf_audit")

        # В legacy режиме Вариант 2 имеет длинные сплошные корпуса (> 100 м)
        # В режиме ДОМ.РФ Вариант 2 и 3 разбиваются на секции <= 80 м
        self.assertGreater(v2_legacy_audit["max_facade_length_m"], 85.0)
        self.assertLessEqual(v2_dom_rf_audit["max_facade_length_m"], 85.0)
        self.assertLessEqual(v3_dom_rf_audit["max_facade_length_m"], 85.0)

        # Число зданий в Варианте 2 при ДОМ.РФ должно возрасти из-за расщепления длинных корпусов
        v2_legacy_b_count = len(res_legacy["variants"][1]["buildings"])
        v2_dom_rf_b_count = len(res_dom_rf["variants"][1]["buildings"])
        self.assertGreater(v2_dom_rf_b_count, v2_legacy_b_count)

    def test_dom_rf_central_preset_applied_to_all_variants(self):
        """Проверка: при dom_rf_preset='central' все 3 варианта получают центральную модель."""
        params = {
            "site_mode": "concept",
            "concept_width": 200,
            "concept_depth": 160,
            "target_floors": 18,
            "typology": "AUTO",
            "dom_rf_preset": "central",
            "enable_insolation": False,
        }
        res = run_pipeline(params)
        variants = res["variants"]

        for idx, var in enumerate(variants):
            var_id = var["variant_id"]
            audit = var.get("dom_rf_audit")
            self.assertIsNotNone(audit, f"{var_id} должен содержать dom_rf_audit")
            self.assertEqual(audit["model_id"], "central", f"{var_id} model_id должен быть 'central'")
            self.assertIn("Центральная модель", audit["model_name"])

        # Вариант 3 (комфорт) в центральной модели ограничен базовой этажностью (<= 9 эт.)
        v3_floors = variants[2]["floors"]
        self.assertLessEqual(v3_floors, 9, "Вариант 3 комфорт-класс должен быть ограничен базовой этажностью 9 эт.")

    def test_height_limit_and_ground_parking_propagated_to_all_variants(self):
        """Проверка: предельная высота и режим только наземной парковки передаются во все 3 варианта."""
        params = {
            "site_mode": "concept",
            "concept_width": 200,
            "concept_depth": 160,
            "target_floors": 16,
            "max_building_height_m": 24.0,  # 24 м при высоте этажа 3.0 м -> макс 8 этажей
            "only_ground_parking": True,
            "enable_insolation": False,
        }
        res = run_pipeline(params)
        variants = res["variants"]

        for idx, var in enumerate(variants):
            var_id = var["variant_id"]
            # Этажность не должна превышать 8 этажей ни в одном из вариантов
            self.assertLessEqual(var["floors"], 8, f"{var_id} этажность не должна превышать 8 при лимите высоты 24 м")
            for b in var["buildings"]:
                self.assertLessEqual(b["floors"], 8, f"{var_id} корпус {b['name']} превышает 8 этажей")

            # В режиме only_ground_parking подземных машиномест быть не должно
            tep = var["tep"]
            self.assertEqual(tep["parking_underground"], 0, f"{var_id} не должен требовать подземную парковку")


if __name__ == "__main__":
    unittest.main()
