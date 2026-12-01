"""Тесты для модуля стандартов ДОМ.РФ (src/standards/dom_rf.py)."""

import unittest
from shapely.geometry import Polygon, box

from src.models.site import Site
from src.models.building import Building, PlacedSection
from src.models.section import SectionType
from src.standards.dom_rf import (
    DomRfTargetModel,
    DOM_RF_MODELS,
    get_dom_rf_model,
    evaluate_dom_rf_compliance,
)


class TestDomRfStandard(unittest.TestCase):
    """Набор тестов для оцифрованного Стандарта ДОМ.РФ."""

    def setUp(self):
        self.site = Site(boundary=box(0, 0, 150, 120))  # 18 000 кв.м
        self.sec_type = SectionType(
            id="test_mid",
            name="Рядовая секция",
            width=28.0,
            depth=15.0,
            floor_area=420.0,
            min_floors=5,
            max_floors=9,
            default_floors=8,
            category="MIDDLE",
        )

    def test_dom_rf_presets_exist(self):
        """Проверка наличия всех 3 базовых моделей ДОМ.РФ."""
        self.assertIn("medium_rise", DOM_RF_MODELS)
        self.assertIn("central", DOM_RF_MODELS)
        self.assertIn("low_rise", DOM_RF_MODELS)

        med = get_dom_rf_model("medium_rise")
        self.assertEqual(med.model_type, DomRfTargetModel.MEDIUM_RISE)
        self.assertEqual(med.base_floors_min, 5)
        self.assertEqual(med.base_floors_max, 9)
        self.assertEqual(med.accent_floors_max, 14)
        self.assertEqual(med.max_facade_length_m, 80.0)
        self.assertAlmostEqual(med.min_courtyard_ratio_dh, 1.2)

        cen = get_dom_rf_model("central")
        self.assertEqual(cen.accent_floors_max, 25)
        self.assertEqual(cen.target_far_max, 3.2)

        low = get_dom_rf_model("low_rise")
        self.assertEqual(low.base_floors_max, 4)
        self.assertEqual(low.target_far_max, 0.8)

    def test_evaluate_dom_rf_compliance_empty(self):
        """Проверка аудита при пустом списке зданий."""
        res = evaluate_dom_rf_compliance(self.site, [])
        self.assertFalse(res.is_compliant)
        self.assertEqual(res.overall_score_percent, 0.0)

    def test_evaluate_dom_rf_compliance_valid_medium_rise(self):
        """Проверка аудита для корректной среднеэтажной застройки."""
        # Создаем 2 корпуса по 2 секции (длина каждого 56 м <= 80 м, 8 этажей)
        b1_secs = [
            PlacedSection(self.sec_type, 20, 30, 0.0, 8),
            PlacedSection(self.sec_type, 48, 30, 0.0, 8),
        ]
        b2_secs = [
            PlacedSection(self.sec_type, 20, 80, 0.0, 8),
            PlacedSection(self.sec_type, 48, 80, 0.0, 8),
        ]
        b1 = Building(sections=b1_secs, typology="LINEAR")
        b2 = Building(sections=b2_secs, typology="LINEAR")

        res = evaluate_dom_rf_compliance(self.site, [b1, b2], model_id="medium_rise")
        self.assertTrue(res.is_facade_length_compliant)
        self.assertTrue(res.is_accent_share_compliant)
        self.assertTrue(res.is_bcr_compliant)
        self.assertTrue(res.is_far_compliant)
        self.assertTrue(res.overall_score_percent >= 80.0)
        self.assertTrue(res.is_compliant)

    def test_evaluate_dom_rf_compliance_facade_excess(self):
        """Проверка обнаружения превышения длины фасада (> 80 м)."""
        # 4 секции по 28 м = 112 м (> 80 м)
        b_secs = [
            PlacedSection(self.sec_type, 20 + i * 28, 30, 0.0, 8)
            for i in range(4)
        ]
        b = Building(sections=b_secs, typology="LINEAR")
        res = evaluate_dom_rf_compliance(self.site, [b], model_id="medium_rise")
        self.assertFalse(res.is_facade_length_compliant)
        self.assertTrue(any("Длина сплошного фасада" in r for r in res.recommendations))

    def test_quality_index_all_criteria_perfect(self):
        """Проверка 100% композитного индекса качества при соблюдении всех 6 критериев."""
        # Создаем коммерческую секцию для 100% активного фронта
        sec_comm = SectionType(
            id="test_comm",
            name="Секция с ритейлом",
            width=28.0,
            depth=15.0,
            floor_area=420.0,
            min_floors=5,
            max_floors=9,
            default_floors=8,
            category="MIDDLE",
            has_commercial_ground=True,
            commercial_area_ground=350.0,
        )
        b1_secs = [
            PlacedSection(sec_comm, 20, 30, 0.0, 8),
            PlacedSection(sec_comm, 48, 30, 0.0, 8),
        ]
        b2_secs = [
            PlacedSection(sec_comm, 20, 80, 0.0, 8),
            PlacedSection(sec_comm, 48, 80, 0.0, 8),
        ]
        b1 = Building(sections=b1_secs, typology="LINEAR")
        b2 = Building(sections=b2_secs, typology="LINEAR")

        res = evaluate_dom_rf_compliance(
            self.site,
            [b1, b2],
            model_id="medium_rise",
            car_free_courtyard=True,
            green_ratio=0.30,
        )

        # Все 6 критериев соблюдены: 20 + 20 + 15 + 15 + 15 + 15 = 100%
        self.assertEqual(res.quality_index_percent, 100.0)
        self.assertEqual(res.overall_score_percent, 100.0)
        self.assertTrue(res.is_compliant)
        self.assertTrue(res.is_facade_length_compliant)
        self.assertTrue(res.is_courtyard_ratio_compliant)
        self.assertTrue(res.is_courtyard_dh_compliant)
        self.assertTrue(res.is_accent_share_compliant)
        self.assertTrue(res.is_active_front_compliant)
        self.assertTrue(res.is_green_ratio_compliant)
        self.assertTrue(res.is_car_free_courtyard_compliant)
        self.assertEqual(len(res.recommendations), 0)

    def test_quality_index_weights_breakdown(self):
        """Проверка точных весов 6 критериев индекса качества среды ДОМ.РФ."""
        # Базовая идеальная конфигурация (длина 56 м, D=40 м, H=24 м, коммерция, зелень, без машин)
        sec_comm = SectionType(
            id="test_comm_w",
            name="Секция",
            width=28.0,
            depth=15.0,
            floor_area=420.0,
            min_floors=5,
            max_floors=9,
            default_floors=8,
            category="MIDDLE",
            has_commercial_ground=True,
            commercial_area_ground=350.0,
        )

        def make_base_buildings():
            b1 = Building(
                sections=[
                    PlacedSection(sec_comm, 20, 30, 0.0, 8),
                    PlacedSection(sec_comm, 48, 30, 0.0, 8),
                ],
                typology="LINEAR",
            )
            b2 = Building(
                sections=[
                    PlacedSection(sec_comm, 20, 80, 0.0, 8),
                    PlacedSection(sec_comm, 48, 80, 0.0, 8),
                ],
                typology="LINEAR",
            )
            return [b1, b2]

        # 1. Нарушение лимита длины фасада (вес 20%) -> 100 - 20 = 80%
        b_long = Building(
            sections=[PlacedSection(sec_comm, 20 + i * 28, 30, 0.0, 8) for i in range(4)],
            typology="LINEAR",
        )
        b_partner = Building(
            sections=[PlacedSection(sec_comm, 20, 80, 0.0, 8)],
            typology="LINEAR",
        )
        res_facade = evaluate_dom_rf_compliance(
            self.site,
            [b_long, b_partner],
            car_free_courtyard=True,
            green_ratio=0.30,
        )
        self.assertFalse(res_facade.is_facade_length_compliant)
        self.assertEqual(res_facade.quality_index_percent, 80.0)
        self.assertTrue(any("Длина сплошного фасада" in r for r in res_facade.recommendations))

        # 2. Нарушение пропорций двора D/H (вес 20%) -> 100 - 20 = 80%
        # Корпуса слишком близко: y=30 и y=42 при высоте 24 м -> D=0-12 м, D/H < 0.5
        b_close1 = Building(
            sections=[PlacedSection(sec_comm, 20, 30, 0.0, 8)],
            typology="LINEAR",
        )
        b_close2 = Building(
            sections=[PlacedSection(sec_comm, 20, 48, 0.0, 8)],  # расстояние 48-15-30 = 3м
            typology="LINEAR",
        )
        res_dh = evaluate_dom_rf_compliance(
            self.site,
            [b_close1, b_close2],
            car_free_courtyard=True,
            green_ratio=0.30,
        )
        self.assertFalse(res_dh.is_courtyard_ratio_compliant)
        self.assertFalse(res_dh.is_courtyard_dh_compliant)
        self.assertEqual(res_dh.quality_index_percent, 80.0)
        self.assertTrue(any("Отношение ширины двора" in r for r in res_dh.recommendations))

        # 3. Нарушение доли акцентов 80/20 (вес 15%) -> 100 - 15 = 85%
        # Здания 14 этажей (> 9 базовых) составляют 100% площади
        sec_tall = SectionType(
            id="test_tall",
            name="Башня-акцент",
            width=28.0,
            depth=15.0,
            floor_area=420.0,
            min_floors=5,
            max_floors=25,
            default_floors=14,
            category="MIDDLE",
            has_commercial_ground=True,
            commercial_area_ground=350.0,
        )
        b_tall1 = Building(
            sections=[
                PlacedSection(sec_tall, 20, 30, 0.0, 14),
                PlacedSection(sec_tall, 48, 30, 0.0, 14),
            ],
            typology="LINEAR",
        )
        b_tall2 = Building(
            sections=[
                PlacedSection(sec_tall, 20, 100, 0.0, 14),
                PlacedSection(sec_tall, 48, 100, 0.0, 14),
            ],
            typology="LINEAR",
        )
        res_accent = evaluate_dom_rf_compliance(
            self.site,
            [b_tall1, b_tall2],
            car_free_courtyard=True,
            green_ratio=0.30,
        )
        self.assertFalse(res_accent.is_accent_share_compliant)
        self.assertEqual(res_accent.quality_index_percent, 85.0)
        self.assertTrue(any("Доля высотных акцентов" in r for r in res_accent.recommendations))

        # 4. Нарушение активного фронта (вес 15%) -> 100 - 15 = 85%
        res_front = evaluate_dom_rf_compliance(
            self.site,
            make_base_buildings(),
            active_front_share=0.05,  # 5% < 20%
            car_free_courtyard=True,
            green_ratio=0.30,
        )
        self.assertFalse(res_front.is_active_front_compliant)
        self.assertEqual(res_front.quality_index_percent, 85.0)
        self.assertTrue(any("активного фронта" in r for r in res_front.recommendations))

        # 5. Нарушение баланса озеленения (вес 15%) -> 100 - 15 = 85%
        res_green = evaluate_dom_rf_compliance(
            self.site,
            make_base_buildings(),
            car_free_courtyard=True,
            green_ratio=0.10,  # 10% < 25%
        )
        self.assertFalse(res_green.is_green_ratio_compliant)
        self.assertEqual(res_green.quality_index_percent, 85.0)
        self.assertTrue(any("озеленения" in r for r in res_green.recommendations))

        # 6. Нарушение концепции «Двор без машин» (вес 15%) -> 100 - 15 = 85%
        res_car = evaluate_dom_rf_compliance(
            self.site,
            make_base_buildings(),
            car_free_courtyard=False,  # машины во дворе
            green_ratio=0.30,
        )
        self.assertFalse(res_car.is_car_free_courtyard_compliant)
        self.assertEqual(res_car.quality_index_percent, 85.0)
        self.assertTrue(any("Двор без машин" in r for r in res_car.recommendations))

    def test_quality_index_multiple_failures_and_recommendations(self):
        """Проверка суммирования штрафов и генерации рекомендаций при множественных дефектах."""
        # 4 секции (> 80 м) = -20%
        # Машины во дворе = -15%
        # Озеленение 10% (< 25%) = -15%
        # Активный фронт 0% (< 20%) = -15%
        # Итого качество: 100 - 20 - 15 - 15 - 15 = 35% (не соответствует Стандарту)
        b_bad = Building(
            sections=[PlacedSection(self.sec_type, 20 + i * 28, 30, 0.0, 8) for i in range(4)],
            typology="LINEAR",
        )
        res = evaluate_dom_rf_compliance(
            self.site,
            [b_bad],
            active_front_share=0.0,
            car_free_courtyard=False,
            green_ratio=0.10,
        )

        self.assertEqual(res.quality_index_percent, 35.0)
        self.assertFalse(res.is_compliant)
        self.assertFalse(res.is_facade_length_compliant)
        self.assertFalse(res.is_active_front_compliant)
        self.assertFalse(res.is_green_ratio_compliant)
        self.assertFalse(res.is_car_free_courtyard_compliant)

        # Должно быть сформировано минимум 4 конструктивные рекомендации
        self.assertGreaterEqual(len(res.recommendations), 4)
        recs_text = " ".join(res.recommendations)
        self.assertIn("Длина сплошного фасада", recs_text)
        self.assertIn("активного фронта", recs_text)
        self.assertIn("озеленения", recs_text)
        self.assertIn("Двор без машин", recs_text)

    def test_dom_rf_audit_result_backward_compatibility_and_dict(self):
        """Проверка обратной совместимости полей и метода to_dict."""
        res = evaluate_dom_rf_compliance(self.site, [])
        self.assertEqual(res.quality_index_percent, 0.0)
        self.assertEqual(res.overall_score_percent, 0.0)
        self.assertTrue(hasattr(res, "is_courtyard_dh_compliant"))
        self.assertTrue(hasattr(res, "is_courtyard_ratio_compliant"))
        self.assertTrue(hasattr(res, "is_accent_share_compliant"))
        self.assertTrue(hasattr(res, "is_green_ratio_compliant"))
        self.assertTrue(hasattr(res, "active_front_share_percent"))
        self.assertTrue(hasattr(res, "recommendations"))

        d = res.to_dict()
        self.assertIsInstance(d, dict)
        self.assertIn("quality_index_percent", d)
        self.assertIn("overall_score_percent", d)
        self.assertIn("is_courtyard_dh_compliant", d)
        self.assertIn("recommendations", d)


if __name__ == "__main__":
    unittest.main()
