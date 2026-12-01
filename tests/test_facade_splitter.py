"""Тесты для модуля лимита фасадов и пластики объемов (src/morphology/facade_splitter.py)."""

import unittest
from shapely.geometry import box

from src.models.building import Building, PlacedSection
from src.models.section import SectionType
from src.morphology.facade_splitter import (
    can_split_building,
    enforce_facade_length_limit,
    apply_facade_staggering,
    get_max_continuous_facade_length,
)


class TestFacadeSplitter(unittest.TestCase):
    """Набор тестов для алгоритма лимита длины фасадов и сбивки осей."""

    def setUp(self):
        self.sec_type = SectionType(
            id="mid",
            name="Рядовая",
            width=28.0,
            depth=15.0,
            floor_area=420.0,
            min_floors=5,
            max_floors=9,
            default_floors=8,
            category="MIDDLE",
            floor_height=3.0,
            ground_floor_height=4.0,
        )
        self.sec_corner = SectionType(
            id="cor",
            name="Угловая",
            width=17.0,
            depth=17.0,
            width_small=17.0,
            depth_small=17.0,
            floor_area=289.0,
            min_floors=5,
            max_floors=9,
            default_floors=8,
            category="CORNER",
            floor_height=3.0,
            ground_floor_height=4.0,
        )

    def test_can_split_building(self):
        """Проверка детекции превышения лимита длины фасада (80 м)."""
        # 2 секции по 28 м = 56 м (< 80 м)
        b_short = Building(sections=[
            PlacedSection(self.sec_type, 20, 30, 0.0, 8),
            PlacedSection(self.sec_type, 48, 30, 0.0, 8),
        ], typology="LINEAR")
        self.assertFalse(can_split_building(b_short, max_length_m=80.0))

        # 4 секции по 28 м = 112 м (> 80 м)
        b_long = Building(sections=[
            PlacedSection(self.sec_type, 20 + i * 28, 30, 0.0, 8)
            for i in range(4)
        ], typology="LINEAR")
        self.assertTrue(can_split_building(b_long, max_length_m=80.0))

        # Здание 90+ м (3 секции по 32 м = 96 м)
        sec_32 = SectionType(
            id="mid32",
            name="Рядовая 32м",
            width=32.0,
            depth=15.0,
            floor_area=480.0,
            min_floors=5,
            max_floors=9,
            default_floors=8,
            category="MIDDLE",
        )
        b_96m = Building(sections=[
            PlacedSection(sec_32, 20 + i * 32, 30, 0.0, 8)
            for i in range(3)
        ], typology="LINEAR")
        self.assertTrue(can_split_building(b_96m, max_length_m=80.0))

        # П-образный корпус с нормативными габаритами (задний фасад 62 м, крылья 56 м)
        b_u_ok = Building(sections=[
            PlacedSection(self.sec_corner, 10, 10, 0.0, 8),
            PlacedSection(self.sec_type, 38, 10, 0.0, 8),
            PlacedSection(self.sec_corner, 66, 10, 0.0, 8),
            PlacedSection(self.sec_type, 10, -25, 90.0, 8),
            PlacedSection(self.sec_type, 66, -25, 90.0, 8),
        ], typology="U_SHAPE")
        self.assertFalse(can_split_building(b_u_ok, max_length_m=80.0))

        # Г-образный корпус с нормативными габаритами (крыло 1 = 56 м, крыло 2 = 45 м)
        b_l_ok = Building(sections=[
            PlacedSection(self.sec_corner, 10, 10, 0.0, 8),
            PlacedSection(self.sec_type, 38, 10, 0.0, 8),
            PlacedSection(self.sec_type, 10, 45, 90.0, 8),
        ], typology="L_SHAPE")
        self.assertFalse(can_split_building(b_l_ok, max_length_m=80.0))

    def test_enforce_facade_length_limit_splits_into_two(self):
        """Проверка разрезания здания 112 м на два корпуса по 56 м с зазором >= 12 м."""
        b_long = Building(sections=[
            PlacedSection(self.sec_type, 20 + i * 28, 30, 0.0, 8)
            for i in range(4)
        ], typology="LINEAR")

        split_res = enforce_facade_length_limit(b_long, max_length_m=80.0, gap_m=12.0)
        self.assertEqual(len(split_res), 2)

        b1, b2 = split_res[0], split_res[1]
        self.assertEqual(len(b1.sections), 2)
        self.assertEqual(len(b2.sections), 2)

        # Длина каждого корпуса <= 80 м
        len1 = sum(s.section_type.width for s in b1.sections)
        len2 = sum(s.section_type.width for s in b2.sections)
        self.assertLessEqual(len1, 80.0)
        self.assertLessEqual(len2, 80.0)

        # Сохранение стартовой позиции Chunk 0 на своем месте
        self.assertAlmostEqual(b1.sections[0].x, 20.0, places=3)
        self.assertAlmostEqual(b1.sections[0].y, 30.0, places=3)
        self.assertAlmostEqual(b1.sections[1].x, 48.0, places=3)

        # Chunk 1 сдвинут вперед по вектору оси на gap_m = 12.0 м
        # Исходный x для секции 2 был 76.0 -> 76.0 + 12.0 = 88.0
        self.assertAlmostEqual(b2.sections[0].x, 88.0, places=3)
        self.assertAlmostEqual(b2.sections[0].y, 30.0, places=3)

        # Расстояние между корпусами должно быть не менее 12 м
        gap = b1.footprint.distance(b2.footprint)
        self.assertGreaterEqual(gap, 11.9)

    def test_enforce_facade_length_limit_90m_plus(self):
        """Проверка деления протяженного корпуса 90+ м (100 м) с нормативным зазором >= 12 м."""
        sec_25 = SectionType(
            id="mid25",
            name="Рядовая 25м",
            width=25.0,
            depth=15.0,
            floor_area=375.0,
            min_floors=5,
            max_floors=9,
            default_floors=8,
            category="MIDDLE",
        )
        # 4 секции по 25 м = 100 м (> 80 м)
        b_100m = Building(sections=[
            PlacedSection(sec_25, 10 + i * 25, 50, 0.0, 8)
            for i in range(4)
        ], typology="LINEAR")

        res = enforce_facade_length_limit(b_100m, max_length_m=80.0, gap_m=12.0)
        self.assertEqual(len(res), 2)

        # Chunk 0: 3 секции по 25 м = 75 м (<= 80 м)
        # Chunk 1: 1 секция 25 м (<= 80 м)
        self.assertEqual(len(res[0].sections), 3)
        self.assertEqual(len(res[1].sections), 1)

        len0 = sum(s.section_type.width for s in res[0].sections)
        len1 = sum(s.section_type.width for s in res[1].sections)
        self.assertLessEqual(len0, 80.0)
        self.assertLessEqual(len1, 80.0)

        # Chunk 0 не сдвигается
        self.assertAlmostEqual(res[0].sections[0].x, 10.0, places=3)
        self.assertAlmostEqual(res[0].sections[0].y, 50.0, places=3)

        # Зазор между пятнами >= 12 м
        dist = res[0].footprint.distance(res[1].footprint)
        self.assertGreaterEqual(dist, 11.9)

    def test_enforce_facade_length_limit_three_chunks(self):
        """Проверка разделения длинного здания (168 м) на 3 независимых объема с зазорами."""
        # 6 секций по 28 м = 168 м
        b_168m = Building(sections=[
            PlacedSection(self.sec_type, 20 + i * 28, 40, 0.0, 8)
            for i in range(6)
        ], typology="LINEAR")

        split_res = enforce_facade_length_limit(b_168m, max_length_m=80.0, gap_m=12.0)
        self.assertEqual(len(split_res), 3)

        # Каждый блок имеет длину <= 80 м
        for b in split_res:
            blen = sum(s.section_type.width for s in b.sections)
            self.assertLessEqual(blen, 80.0)

        # Chunk 0 на своем месте (shift = 0)
        self.assertAlmostEqual(split_res[0].sections[0].x, 20.0, places=3)

        # Chunk 1 сдвинут на 12 м, Chunk 2 сдвинут на 24 м
        # Chunk 0: секции 0, 1 (x=20, x=48)
        # Chunk 1: секции 2, 3 (x=76 + 12 = 88, x=104 + 12 = 116)
        # Chunk 2: секции 4, 5 (x=132 + 24 = 156, x=160 + 24 = 184)
        self.assertAlmostEqual(split_res[1].sections[0].x, 88.0, places=3)
        self.assertAlmostEqual(split_res[2].sections[0].x, 156.0, places=3)

        # Зазоры между соседними корпусами >= 12 м
        gap01 = split_res[0].footprint.distance(split_res[1].footprint)
        gap12 = split_res[1].footprint.distance(split_res[2].footprint)
        self.assertGreaterEqual(gap01, 11.9)
        self.assertGreaterEqual(gap12, 11.9)

    def test_enforce_facade_length_limit_u_shape_compliant_not_split(self):
        """Нормативный П-образный корпус (крылья <= 80 м) не должен разрезаться."""
        b_u = Building(sections=[
            PlacedSection(self.sec_corner, 10, 10, 0.0, 8),
            PlacedSection(self.sec_type, 38, 10, 0.0, 8),
            PlacedSection(self.sec_corner, 66, 10, 0.0, 8),
            PlacedSection(self.sec_type, 10, -25, 90.0, 8),
            PlacedSection(self.sec_type, 66, -25, 90.0, 8),
        ], typology="U_SHAPE")

        res = enforce_facade_length_limit(b_u, max_length_m=80.0, gap_m=12.0)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].typology, "U_SHAPE")
        self.assertEqual(len(res[0].sections), 5)

    def test_enforce_facade_length_limit_l_shape_splitting(self):
        """Г-образный корпус с протяженным крылом (112 м > 80 м) разделяется на L_SHAPE и LINEAR."""
        # Угол + 4 рядовые по 28 м вдоль X (17 + 112 = 129 м > 80 м) + 1 рядовая вдоль Y (28 м)
        b_l_long = Building(sections=[
            PlacedSection(self.sec_corner, 0, 0, 0.0, 8),
            PlacedSection(self.sec_type, 28, 0, 0.0, 8),
            PlacedSection(self.sec_type, 56, 0, 0.0, 8),
            PlacedSection(self.sec_type, 84, 0, 0.0, 8),
            PlacedSection(self.sec_type, 112, 0, 0.0, 8),
            PlacedSection(self.sec_type, 0, 28, 90.0, 8),
        ], typology="L_SHAPE")

        self.assertTrue(can_split_building(b_l_long, max_length_m=80.0))
        res = enforce_facade_length_limit(b_l_long, max_length_m=80.0, gap_m=12.0)
        self.assertEqual(len(res), 2)

        # Chunk 0 сохраняет стартовую позицию угла (0, 0)
        corner_s = res[0].sections[0]
        self.assertAlmostEqual(corner_s.x, 0.0, places=3)
        self.assertAlmostEqual(corner_s.y, 0.0, places=3)

        # Все полученные корпуса удовлетворяют лимиту <= 80 м
        for b in res:
            self.assertLessEqual(get_max_continuous_facade_length(b), 80.0)

        # Зазор между корпусами >= 12 м
        gap = res[0].footprint.distance(res[1].footprint)
        self.assertGreaterEqual(gap, 11.9)

    def test_apply_facade_staggering(self):
        """Проверка сбивки осей секций (чередование отступа вглубь на 2 м)."""
        b_linear = Building(sections=[
            PlacedSection(self.sec_type, 20 + i * 28, 30, 0.0, 8)
            for i in range(3)
        ], typology="LINEAR")

        staggered_b = apply_facade_staggering(b_linear, offset_m=2.0)
        self.assertEqual(len(staggered_b.sections), 3)

        # Нормаль к горизонтальному фасаду (angle=0) направлена по оси Y
        # Секция 0: Y = 30
        # Секция 1: Y = 30 + 2.0 = 32.0 (ризалит)
        # Секция 2: Y = 30
        y0 = staggered_b.sections[0].y
        y1 = staggered_b.sections[1].y
        y2 = staggered_b.sections[2].y

        self.assertAlmostEqual(y0, 30.0, places=2)
        self.assertAlmostEqual(y1, 32.0, places=2)
        self.assertAlmostEqual(y2, 30.0, places=2)

        # Сохранение геометрии, ориентации и этажности
        for orig, stag in zip(b_linear.sections, staggered_b.sections):
            self.assertEqual(orig.floors, stag.floors)
            self.assertEqual(orig.angle, stag.angle)
            self.assertEqual(orig.section_type.id, stag.section_type.id)
            self.assertEqual(orig.effective_floor_height, stag.effective_floor_height)

    def test_apply_facade_staggering_rotated_building(self):
        """Проверка сбивки осей секций для повернутого здания (angle = 90°)."""
        # Секции вытянуты вдоль оси Y (фасад перпендикулярен оси X)
        b_rotated = Building(sections=[
            PlacedSection(self.sec_type, 40, 20 + i * 28, 90.0, 8)
            for i in range(3)
        ], typology="LINEAR")

        staggered_b = apply_facade_staggering(b_rotated, offset_m=2.0)
        self.assertEqual(len(staggered_b.sections), 3)

        # Нормаль к фасаду при angle=90°: (-sin(90), cos(90)) = (-1, 0)
        # Секция 0: X = 40.0
        # Секция 1: X = 40.0 - 2.0 = 38.0
        # Секция 2: X = 40.0
        self.assertAlmostEqual(staggered_b.sections[0].x, 40.0, places=2)
        self.assertAlmostEqual(staggered_b.sections[1].x, 38.0, places=2)
        self.assertAlmostEqual(staggered_b.sections[2].x, 40.0, places=2)

        # Y координаты не смещаются
        self.assertAlmostEqual(staggered_b.sections[1].y, 48.0, places=2)

    def test_apply_facade_staggering_preserves_corners(self):
        """Проверка фиксации угловых секций (CORNER) при сбивке осей."""
        b_corner = Building(sections=[
            PlacedSection(self.sec_corner, 10, 10, 0.0, 8),
            PlacedSection(self.sec_type, 38, 10, 0.0, 8),
            PlacedSection(self.sec_type, 66, 10, 0.0, 8),
        ], typology="L_SHAPE")

        staggered = apply_facade_staggering(b_corner, offset_m=2.0)
        # Секция 0 (угловая, idx=0) — без сдвига
        # Секция 1 (рядовая, idx=1) — сдвиг по Y на 2.0
        # Секция 2 (рядовая, idx=2) — без сдвига
        self.assertAlmostEqual(staggered.sections[0].x, 10.0, places=2)
        self.assertAlmostEqual(staggered.sections[0].y, 10.0, places=2)
        self.assertAlmostEqual(staggered.sections[1].y, 12.0, places=2)
        self.assertAlmostEqual(staggered.sections[2].y, 10.0, places=2)


if __name__ == "__main__":
    unittest.main()
