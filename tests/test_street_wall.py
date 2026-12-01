"""Тесты для модуля уличного фронта и замыкания углов (src/morphology/street_wall.py)."""

import math
import unittest
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box

from src.models.building import Building, PlacedSection
from src.models.section import SectionType
from src.morphology.street_wall import (
    StreetEdge,
    extract_street_frontages,
    align_building_to_street,
    orient_courtyard_inward,
    detect_block_corners,
    place_corner_building,
)


class TestStreetWall(unittest.TestCase):
    """Набор тестов для алгоритма выравнивания фасадов вдоль улиц и ориентации дворов."""

    def setUp(self):
        # Квартал 120 x 80 метров
        self.block_poly = box(0, 0, 120, 80)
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
        )
        self.corner_sec_type = SectionType(
            id="cor",
            name="Угловая",
            width=28.0,
            depth=28.0,
            floor_area=560.0,
            min_floors=5,
            max_floors=12,
            default_floors=10,
            category="CORNER",
            width_small=17.0,
            depth_small=17.0,
        )

    def test_extract_street_frontages(self):
        """Проверка извлечения уличных ребер и внутренних нормалей для прямоугольного квартала."""
        edges = extract_street_frontages(self.block_poly, min_length=20.0)
        self.assertEqual(len(edges), 4)

        # Южное ребро (0,0) -> (120,0): внутренняя нормаль должна смотреть вверх (Y > 0)
        south_edge = min(edges, key=lambda e: (e.start[1] + e.end[1]))
        self.assertAlmostEqual(south_edge.inward_normal[0], 0.0, places=2)
        self.assertAlmostEqual(south_edge.inward_normal[1], 1.0, places=2)

        # Северное ребро: нормаль должна смотреть вниз (Y < 0)
        north_edge = max(edges, key=lambda e: (e.start[1] + e.end[1]))
        self.assertAlmostEqual(north_edge.inward_normal[0], 0.0, places=2)
        self.assertAlmostEqual(north_edge.inward_normal[1], -1.0, places=2)

        # Проверка свойств StreetEdge: midpoint и tangent
        self.assertAlmostEqual(south_edge.midpoint[1], 0.0, places=2)
        self.assertGreater(math.hypot(south_edge.tangent[0], south_edge.tangent[1]), 0.99)
        self.assertTrue(any(e.is_primary for e in edges))

    def test_extract_street_frontages_complex_polygon(self):
        """Проверка извлечения уличных ребер для сложного L-образного полигона."""
        # L-образный квартал
        l_poly = Polygon([(0, 0), (120, 0), (120, 40), (50, 40), (50, 100), (0, 100), (0, 0)])
        edges = extract_street_frontages(l_poly, min_length=20.0)
        self.assertGreaterEqual(len(edges), 5)

        # Для каждого извлеченного ребра внутренняя нормаль должна указывать внутрь полигона
        for edge in edges:
            mid_x, mid_y = edge.midpoint
            nx, ny = edge.inward_normal
            test_pt = Point(mid_x + nx * 0.5, mid_y + ny * 0.5)
            self.assertTrue(
                l_poly.contains(test_pt) or l_poly.distance(test_pt) < 1e-4,
                f"Нормаль ребра {edge.start}->{edge.end} не указывает внутрь L-полигона",
            )

    def test_extract_street_frontages_multipolygon(self):
        """Проверка устойчивой обработки MultiPolygon."""
        poly1 = box(0, 0, 50, 50)
        poly2 = box(70, 0, 120, 50)
        mp = MultiPolygon([poly1, poly2])
        edges = extract_street_frontages(mp, min_length=20.0)
        self.assertEqual(len(edges), 8)

    def test_extract_street_frontages_with_road_filtering(self):
        """Проверка фильтрации ребер по близости к дорожной сети."""
        # Дорога проходит только вдоль южной стороны (Y = -5 до -15)
        south_road = box(-10, -15, 130, -5)
        edges = extract_street_frontages(self.block_poly, road_polygon=south_road, min_length=20.0)
        # Должно остаться только южное ребро, примыкающее к дороге
        self.assertEqual(len(edges), 1)
        self.assertAlmostEqual(edges[0].start[1], 0.0, places=1)
        self.assertAlmostEqual(edges[0].end[1], 0.0, places=1)

    def test_align_building_to_street(self):
        """Проверка выравнивания здания параллельно ребру улицы с отступом."""
        edges = extract_street_frontages(self.block_poly)
        south_edge = min(edges, key=lambda e: (e.start[1] + e.end[1]))

        # Создаем корпус, повернутый под углом 45 градусов в центре
        b_secs = [
            PlacedSection(self.sec_type, 50, 40, 45.0, 8),
            PlacedSection(self.sec_type, 70, 40, 45.0, 8),
        ]
        b = Building(sections=b_secs, typology="LINEAR")

        aligned_b = align_building_to_street(b, south_edge, setback_m=4.0)
        self.assertEqual(len(aligned_b.sections), 2)

        # Угол секций должен стать параллелен ребру (0.0 градусов)
        for s in aligned_b.sections:
            self.assertAlmostEqual(s.angle % 180.0, south_edge.angle_deg % 180.0, delta=1.0)

        # Здание должно приблизиться к южной границе (Y должно быть ровно setback_m = 4.0)
        fp = aligned_b.footprint
        self.assertAlmostEqual(fp.bounds[1], 4.0, delta=0.1)

    def test_align_building_to_angled_street(self):
        """Проверка строгого отступа и параллельности фасада для диагональной улицы."""
        # Диагональное уличной ребро под углом 30 градусов
        rad30 = math.radians(30.0)
        p1 = (0.0, 0.0)
        p2 = (100.0 * math.cos(rad30), 100.0 * math.sin(rad30))
        diag_line = LineString([p1, p2])
        # Внутренняя нормаль (влево от направления 30°)
        nx, ny = -math.sin(rad30), math.cos(rad30)

        diag_edge = StreetEdge(
            start=p1,
            end=p2,
            length=100.0,
            angle_deg=30.0,
            inward_normal=(nx, ny),
            line=diag_line,
        )

        b_secs = [
            PlacedSection(self.sec_type, 50, 50, 0.0, 8),
            PlacedSection(self.sec_type, 78, 50, 0.0, 8),
        ]
        b = Building(sections=b_secs, typology="LINEAR")

        aligned = align_building_to_street(b, diag_edge, setback_m=5.0)

        # Проверяем поворот всех секций строго параллельно улице (30°)
        for s in aligned.sections:
            self.assertAlmostEqual(s.angle % 180.0, 30.0, delta=1.0)

        # Проверяем отступ: минимальное расстояние от фасада до диагональной прямой ровно 5.0м
        fp = aligned.footprint
        coords = list(fp.exterior.coords)
        dists = [(x - p1[0]) * nx + (y - p1[1]) * ny for x, y in coords]
        min_d = min(dists)
        self.assertAlmostEqual(min_d, 5.0, delta=0.05)
        # Ни одна точка не заступает за красную линию (dist >= 5.0 - eps)
        self.assertGreaterEqual(min_d, 4.95)

    def test_align_building_overstep_recovery(self):
        """Проверка устранения заступа здания за красную линию улицы."""
        edges = extract_street_frontages(self.block_poly)
        south_edge = min(edges, key=lambda e: (e.start[1] + e.end[1]))

        # Здание изначально заступает за красную линию на 5 метров (Y = 2 при глубине 15м -> низ в Y = -5.5)
        b_secs = [PlacedSection(self.sec_type, 50, 2.0, 0.0, 8)]
        b = Building(sections=b_secs, typology="LINEAR")
        self.assertLess(b.footprint.bounds[1], 0.0)  # Заступ за границу

        aligned = align_building_to_street(b, south_edge, setback_m=3.0)
        # После выравнивания заступ полностью устранен, отступ ровно 3.0м
        self.assertAlmostEqual(aligned.footprint.bounds[1], 3.0, delta=0.05)

    def test_orient_courtyard_inward(self):
        """Проверка разворота П-образного двора внутрь приватного пространства квартала."""
        # Создаем П-образный корпус на южной границе, где крылья смотрят наружу (на улицу, Y < 0)
        c_secs = [
            PlacedSection(self.sec_type, 30, 10, 0.0, 8),  # левое крыло южнее основания
            PlacedSection(self.sec_type, 30, 25, 0.0, 8),  # основание
            PlacedSection(self.sec_type, 58, 25, 0.0, 8),  # основание
            PlacedSection(self.sec_type, 58, 10, 0.0, 8),  # правое крыло южнее основания
        ]
        b = Building(sections=c_secs, typology="U_SHAPE")

        # До разворота концы крыльев смотрят на улицу (к Y = 0)
        reoriented_b = orient_courtyard_inward(b, self.block_poly)

        # После разворота концы крыльев должны смотреть к центру квартала (Y > 20)
        wing_y0 = reoriented_b.sections[0].y
        wing_y3 = reoriented_b.sections[3].y
        base_y1 = reoriented_b.sections[1].y
        self.assertTrue(wing_y0 > base_y1 or wing_y3 > base_y1)

    def test_orient_courtyard_inward_already_inward(self):
        """Проверка идемпотентности, если двор уже раскрыт внутрь квартала."""
        # Двор уже раскрыт внутрь (крылья смотрят на север, Y > основания)
        c_secs = [
            PlacedSection(self.sec_type, 30, 30, 0.0, 8),
            PlacedSection(self.sec_type, 30, 15, 0.0, 8),
            PlacedSection(self.sec_type, 58, 15, 0.0, 8),
            PlacedSection(self.sec_type, 58, 30, 0.0, 8),
        ]
        b = Building(sections=c_secs, typology="U_SHAPE")
        reoriented_b = orient_courtyard_inward(b, self.block_poly)

        # Секции не должны разворачиваться повторно
        for orig, res in zip(b.sections, reoriented_b.sections):
            self.assertAlmostEqual(orig.x, res.x, delta=0.01)
            self.assertAlmostEqual(orig.y, res.y, delta=0.01)

    def test_orient_courtyard_with_street_edge(self):
        """Проверка ориентации двора с явной передачей уличного ребра."""
        edges = extract_street_frontages(self.block_poly)
        south_edge = min(edges, key=lambda e: (e.start[1] + e.end[1]))

        # Двор раскрыт на улицу (на юг)
        c_secs = [
            PlacedSection(self.sec_type, 30, 10, 0.0, 8),
            PlacedSection(self.sec_type, 30, 25, 0.0, 8),
            PlacedSection(self.sec_type, 58, 25, 0.0, 8),
            PlacedSection(self.sec_type, 58, 10, 0.0, 8),
        ]
        b = Building(sections=c_secs, typology="U_SHAPE")

        reoriented = orient_courtyard_inward(b, self.block_poly, street_edge=south_edge)
        # Крылья развернулись от улицы
        self.assertGreater(reoriented.sections[0].y, reoriented.sections[1].y)

    def test_detect_block_corners(self):
        """Проверка обнаружения углов квартала (прямоугольник имеет 4 прямых угла ~90°)."""
        corners = detect_block_corners(self.block_poly)
        self.assertEqual(len(corners), 4)
        for c in corners:
            self.assertAlmostEqual(c["angle_deg"], 90.0, delta=2.0)
            self.assertAlmostEqual(c["turn_angle_deg"], 90.0, delta=2.0)
            self.assertTrue(c["is_convex"])
            # Вектор биссектрисы должен быть ненулевым
            bis = c["inward_bisector"]
            self.assertGreater(math.hypot(bis[0], bis[1]), 0.5)

    def test_detect_block_corners_complex_block(self):
        """Проверка обнаружения перекрестков для L-образного квартала (исключение внутренних выемок)."""
        # L-образный квартал с 5 внешними уличными углами и 1 внутренней выемкой (270°)
        l_poly = Polygon([(0, 0), (120, 0), (120, 40), (50, 40), (50, 100), (0, 100), (0, 0)])
        corners = detect_block_corners(l_poly, min_edge_length=15.0)

        # Все найденные углы должны быть строго выпуклыми уличными углами
        self.assertGreaterEqual(len(corners), 5)
        for c in corners:
            self.assertTrue(c["is_convex"])
            self.assertIn(c["corner_type"], ("RIGHT", "ACUTE", "OBTUSE"))
            # Внутренняя выемка (50, 40) не должна определяться как угол перекрестка
            self.assertFalse(
                math.isclose(c["vertex"][0], 50.0, abs_tol=1.0) and math.isclose(c["vertex"][1], 40.0, abs_tol=1.0),
                "Внутренняя дворовая выемка не должна определяться как угол перекрестка",
            )
            # Биссектриса угла должна быть направлена строго внутрь тела квартала
            bx, by = c["inward_bisector"]
            vx, vy = c["vertex"]
            test_pt = Point(vx + bx * 1.0, vy + by * 1.0)
            self.assertTrue(l_poly.contains(test_pt), "Биссектриса угла должна указывать внутрь квартала")

    def test_place_corner_building(self):
        """Проверка размещения угловой доминанты на обнаруженном перекрестке."""
        corners = detect_block_corners(self.block_poly)
        corner_sw = min(corners, key=lambda c: (c["vertex"][0] + c["vertex"][1]))

        corner_b = place_corner_building(corner_sw, self.corner_sec_type, floors=12, setback_m=4.0)
        self.assertEqual(len(corner_b.sections), 1)
        self.assertEqual(corner_b.typology, "CORNER")
        self.assertEqual(corner_b.sections[0].floors, 12)

        # Секция должна быть внутри квартала и не выступать за границы (X >= 0, Y >= 0)
        fp = corner_b.footprint
        self.assertGreaterEqual(fp.bounds[0], 0.0)
        self.assertGreaterEqual(fp.bounds[1], 0.0)


if __name__ == "__main__":
    unittest.main()
