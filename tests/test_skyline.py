"""Тесты для модуля высотного силуэта и пропорций дворов (src/morphology/skyline.py).

Проверяет соответствие Стандарту КРТ ДОМ.РФ:
1. Правило 80/20: ~80% жилой площади/пятна в базовой этажности (5-9 эт.),
   не более 15% (среднеэтажная модель) или 25% (центральная модель) под высотными доминантами.
2. Расположение доминант на северных / северо-восточных углах квартала для сохранения
   солнца во внутреннем дворе.
3. Пропорции дворов D/H >= 1.2 (среднеэтажная) и D/H >= 1.0 (центральная) с каскадным
   понижением южных крыльев к югу.
"""

import unittest
from shapely.geometry import Polygon, box

from src.models.building import Building, PlacedSection
from src.models.section import SectionType
from src.standards.dom_rf import get_dom_rf_model
from src.morphology.skyline import (
    find_best_accent_positions,
    apply_skyline_hierarchy,
    enforce_courtyard_dh_ratio,
)


class TestSkyline(unittest.TestCase):
    """Набор тестов для алгоритма высотного силуэта и контроля D/H."""

    def setUp(self):
        self.block_poly = box(0, 0, 150, 100)
        self.sec_mid = SectionType(
            id="mid",
            name="Рядовая",
            width=28.0,
            depth=15.0,
            floor_area=420.0,
            min_floors=5,
            max_floors=16,
            default_floors=8,
            category="MIDDLE",
        )
        self.sec_tower = SectionType(
            id="tower",
            name="Башня-доминанта",
            width=24.0,
            depth=24.0,
            floor_area=576.0,
            min_floors=7,
            max_floors=25,
            default_floors=16,
            category="TOWER",
        )

    def test_find_best_accent_positions_north_east(self):
        """Проверка выбора северных и северо-восточных углов для размещения доминант."""
        positions = find_best_accent_positions(self.block_poly)
        self.assertGreaterEqual(len(positions), 4)

        # Лучшая точка (#1) должна быть северо-восточным углом (X=150, Y=100)
        best_pt = positions[0]
        self.assertAlmostEqual(best_pt[0], 150.0, delta=1.0)
        self.assertAlmostEqual(best_pt[1], 100.0, delta=1.0)

        # Вторая точка (#2) должна быть северо-западным углом (X=0, Y=100)
        second_pt = positions[1]
        self.assertAlmostEqual(second_pt[0], 0.0, delta=1.0)
        self.assertAlmostEqual(second_pt[1], 100.0, delta=1.0)

        # Южные углы (Y=0) должны идти строго после северных
        self.assertLess(positions[2][1], 100.0)
        self.assertLess(positions[3][1], 100.0)

    def test_find_best_accent_positions_with_custom_corners(self):
        """Проверка работы с пользовательским списком углов."""
        custom_corners = [
            {"vertex": (10.0, 10.0)},
            {"vertex": (140.0, 10.0)},
            {"vertex": (140.0, 90.0)},
            {"vertex": (10.0, 90.0)},
        ]
        positions = find_best_accent_positions(self.block_poly, corners=custom_corners)
        self.assertEqual(len(positions), 4)
        # Лучший угол — северо-восточный (140, 90)
        self.assertAlmostEqual(positions[0][0], 140.0, delta=1.0)
        self.assertAlmostEqual(positions[0][1], 90.0, delta=1.0)

    def test_apply_skyline_hierarchy_medium_rise(self):
        """Проверка правила 80/20 для среднеэтажной модели (до 15% акцентов, до 14 эт.)."""
        # 2 корпуса по 4 секции = 8 секций
        # Северный корпус на Y=80 (секции X: 20, 48, 76, 104)
        # Южный корпус на Y=20 (секции X: 20, 48, 76, 104)
        b_north = Building(sections=[
            PlacedSection(self.sec_mid, 20 + i * 28, 80, 0.0, 8)
            for i in range(4)
        ], typology="LINEAR")
        b_south = Building(sections=[
            PlacedSection(self.sec_mid, 20 + i * 28, 20, 0.0, 8)
            for i in range(4)
        ], typology="LINEAR")

        cfg = get_dom_rf_model("medium_rise")
        calibrated = apply_skyline_hierarchy([b_north, b_south], model_config=cfg)

        all_floors = [s.floors for b in calibrated for s in b.sections]
        accent_floors = [f for f in all_floors if f > cfg.base_floors_max]
        base_floors = [f for f in all_floors if f <= cfg.base_floors_max]

        # Доля акцентов должна быть строго <= 15% (1 секция из 8 = 12.5% <= 15%)
        self.assertEqual(len(accent_floors), 1)
        self.assertEqual(len(base_floors), 7)

        # Акцентная доминанта должна подняться до 14 этажей
        self.assertEqual(accent_floors[0], cfg.accent_floors_max)
        self.assertEqual(accent_floors[0], 14)

        # Доминанта должна разместиться на северо-восточном углу северного корпуса
        north_calibrated = calibrated[0]
        self.assertEqual(north_calibrated.sections[3].floors, 14)
        self.assertEqual(north_calibrated.sections[0].floors, 8)

    def test_apply_skyline_hierarchy_central(self):
        """Проверка правила 80/20 для центральной модели (до 25% акцентов, до 25 эт.)."""
        # 8 секций с поддержкой высокой этажности
        b_north = Building(sections=[
            PlacedSection(self.sec_tower, 20 + i * 28, 80, 0.0, 8)
            for i in range(4)
        ], typology="LINEAR")
        b_south = Building(sections=[
            PlacedSection(self.sec_tower, 20 + i * 28, 20, 0.0, 8)
            for i in range(4)
        ], typology="LINEAR")

        cfg = get_dom_rf_model("central")
        calibrated = apply_skyline_hierarchy([b_north, b_south], model_config=cfg)

        all_floors = [s.floors for b in calibrated for s in b.sections]
        accent_floors = [f for f in all_floors if f > cfg.base_floors_max]
        base_floors = [f for f in all_floors if f <= cfg.base_floors_max]

        # Для центральной модели допустимо до 25% (2 секции из 8 = 25.0% <= 25%)
        self.assertLessEqual(len(accent_floors), 2)
        self.assertGreaterEqual(len(accent_floors), 1)
        self.assertEqual(len(base_floors) + len(accent_floors), 8)

        # Доминанты поднимаются до 25 этажей
        for af in accent_floors:
            self.assertEqual(af, cfg.accent_floors_max)
            self.assertEqual(af, 25)

        # Базовые секции остаются комфортными (7-9 эт.)
        for bf in base_floors:
            self.assertGreaterEqual(bf, cfg.base_floors_min)
            self.assertLessEqual(bf, cfg.base_floors_max)

    def test_enforce_courtyard_dh_ratio_medium_rise(self):
        """Проверка каскадного понижения южного корпуса при тесном дворе (D/H < 1.2)."""
        # Корпус 1 на севере (Y=60), корпус 2 на юге (Y=30), расстояние между ними 15 м
        # Если южный корпус имеет 14 этажей (H = 42 м), то D/H = 15 / 42 = 0.35 (< 1.2)
        b_north = Building(sections=[
            PlacedSection(self.sec_mid, 30, 60, 0.0, 9)
        ], typology="LINEAR")
        b_south = Building(sections=[
            PlacedSection(self.sec_mid, 30, 30, 0.0, 14)
        ], typology="LINEAR")

        res = enforce_courtyard_dh_ratio([b_north, b_south], min_dh_ratio=1.2)
        south_res = res[1]

        # Этажность южного корпуса должна быть понижена для устранения эффекта колодца
        self.assertLess(south_res.sections[0].floors, 14)
        # H <= 15 / 1.2 = 12.5 м -> этажей <= 4-5
        self.assertLessEqual(south_res.sections[0].floors, 5)

    def test_enforce_courtyard_dh_ratio_central_allows_higher_density(self):
        """Проверка пропорций двора: центральная модель (D/H >= 1.0) допускает большую плотность."""
        # Ширина двора D = 21 м
        # Для medium_rise (D/H >= 1.2): H <= 21 / 1.2 = 17.5 м -> ~5 эт.
        # Для central (D/H >= 1.0): H <= 21 / 1.0 = 21.0 м -> ~7 эт.
        b_north = Building(sections=[
            PlacedSection(self.sec_mid, 30, 66, 0.0, 9)
        ], typology="LINEAR")
        b_south = Building(sections=[
            PlacedSection(self.sec_mid, 30, 30, 0.0, 12)
        ], typology="LINEAR")

        res_medium = enforce_courtyard_dh_ratio([b_north, b_south], min_dh_ratio=1.2)
        res_central = enforce_courtyard_dh_ratio([b_north, b_south], model_config="central")

        south_medium_floors = res_medium[1].sections[0].floors
        south_central_floors = res_central[1].sections[0].floors

        # В центральной модели при одинаковом дворе этажность южного корпуса выше
        self.assertGreater(south_central_floors, south_medium_floors)
        self.assertLessEqual(south_medium_floors, 6)
        self.assertGreaterEqual(south_central_floors, 7)

    def test_enforce_courtyard_cascade_south(self):
        """Проверка каскадного понижения южного крыла с несколькими секциями."""
        # Северный корпус на Y=75 (9 эт.)
        # Южный корпус с 3 секциями, вытянутыми по оси Y (меридиональное крыло):
        # секция 0 на Y=45, секция 1 на Y=30, секция 2 на Y=15
        b_north = Building(sections=[
            PlacedSection(self.sec_mid, 30, 75, 0.0, 9)
        ], typology="LINEAR")
        b_south_wing = Building(sections=[
            PlacedSection(self.sec_mid, 30, 45, 0.0, 12),
            PlacedSection(self.sec_mid, 30, 30, 0.0, 12),
            PlacedSection(self.sec_mid, 30, 15, 0.0, 12),
        ], typology="LINEAR")

        res = enforce_courtyard_dh_ratio([b_north, b_south_wing], min_dh_ratio=1.2)
        calibrated_wing = res[1]

        f_north_sec = calibrated_wing.sections[0].floors
        f_mid_sec = calibrated_wing.sections[1].floors
        f_south_sec = calibrated_wing.sections[2].floors

        # Каскад: этажность монотонно убывает к югу
        self.assertGreaterEqual(f_north_sec, f_mid_sec)
        self.assertGreaterEqual(f_mid_sec, f_south_sec)
        self.assertLess(f_south_sec, 12)

    def test_enforce_courtyard_multi_building_cascade(self):
        """Проверка каскада для трёх корпусов с севера на юг."""
        b_north = Building(sections=[PlacedSection(self.sec_mid, 30, 90, 0.0, 14)], typology="LINEAR")
        b_mid = Building(sections=[PlacedSection(self.sec_mid, 30, 55, 0.0, 12)], typology="LINEAR")
        b_south = Building(sections=[PlacedSection(self.sec_mid, 30, 20, 0.0, 12)], typology="LINEAR")

        res = enforce_courtyard_dh_ratio([b_north, b_mid, b_south], min_dh_ratio=1.2)

        # Этажность каскадно убывает от северного корпуса к южному
        self.assertGreaterEqual(res[0].floors, res[1].floors)
        self.assertGreaterEqual(res[1].floors, res[2].floors)

    def test_courtyard_dh_no_change_when_compliant(self):
        """Проверка отсутствия занижения этажности, если D/H уже удовлетворяет норме."""
        # Ширина двора D = 60 м, южный корпус 8 эт. (H = 24 м)
        # D/H = 60 / 24 = 2.5 >= 1.2 -> изменений быть не должно
        b_north = Building(sections=[PlacedSection(self.sec_mid, 30, 80, 0.0, 8)], typology="LINEAR")
        b_south = Building(sections=[PlacedSection(self.sec_mid, 30, 20, 0.0, 8)], typology="LINEAR")

        res = enforce_courtyard_dh_ratio([b_north, b_south], min_dh_ratio=1.2)
        self.assertEqual(res[1].sections[0].floors, 8)

    def test_edge_cases(self):
        """Проверка граничных случаев: пустые списки, одиночные корпуса."""
        self.assertEqual(apply_skyline_hierarchy([]), [])
        self.assertEqual(enforce_courtyard_dh_ratio([]), [])
        self.assertEqual(find_best_accent_positions(Polygon()), [])


if __name__ == "__main__":
    unittest.main()
