"""Тесты модуля посадки застройки вдоль дорог и рёбер квартала (STREET_FRONT)."""

from __future__ import annotations

import types
import unittest

from shapely.geometry import LineString, Polygon

from dashboard_prototype.generator_service import get_config, get_library
from src.core.buildable_area import compute_buildable_area
from src.models.site import Site
from src.placement import PlacementConfig, PlacementEngine, extract_block_edges


class TestStreetFrontLayout(unittest.TestCase):
    """Проверка edge-following расстановки вдоль дорог и границ квартала."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.config = get_config()
        cls.library = get_library()

    def test_trapezoid_site_follows_non_parallel_edges(self) -> None:
        """На трапециевидном участке корпуса ориентируются по разным рёбрам без коллизий."""
        poly = Polygon([(0.0, 0.0), (240.0, 0.0), (190.0, 170.0), (20.0, 130.0)])
        site = Site(boundary=poly)
        compute_buildable_area(site, self.config)

        engine = PlacementEngine(site, self.library, self.config)
        buildings = engine.generate(PlacementConfig(typology="STREET_FRONT", target_floors=12))

        self.assertGreaterEqual(len(buildings), 2)

        angles = {
            round(sec.angle % 180.0, 1)
            for b in buildings
            for sec in b.sections
        }
        self.assertGreaterEqual(
            len(angles),
            2,
            f"Ожидались корпуса с разными углами вдоль рёбер, получено: {angles}",
        )

        buildable_buf = site.buildable_area.buffer(0.5)
        for i, b1 in enumerate(buildings):
            self.assertTrue(
                buildable_buf.contains(b1.footprint),
                f"Корпус {i} вышел за пределы buildable_area",
            )
            for j in range(i + 1, len(buildings)):
                self.assertFalse(
                    b1.footprint.intersects(buildings[j].footprint),
                    f"Коллизия между корпусами {i} и {j}",
                )

    def test_extract_block_edges_prioritizes_road_front(self) -> None:
        """Рёбра, прилегающие к дороге, получают высший приоритет."""
        poly = Polygon([(0.0, 0.0), (120.0, 0.0), (120.0, 100.0), (0.0, 100.0)])
        road = LineString([(-5.0, -10.0), (-5.0, 110.0)])
        edges = extract_block_edges(poly, min_length=25.0, road_geom=road)

        self.assertEqual(len(edges), 4)
        self.assertLess(edges[0]["road_dist"], 10.0)

    def test_street_front_works_with_sub_blocks(self) -> None:
        """Типология STREET_FRONT корректно работает при разбиении участка на sub_blocks."""
        site = Site(boundary=Polygon([(0.0, 0.0), (260.0, 0.0), (260.0, 180.0), (0.0, 180.0)]))
        compute_buildable_area(site, self.config)

        b1 = Polygon([(10.0, 10.0), (120.0, 10.0), (110.0, 170.0), (10.0, 170.0)])
        b2 = Polygon([(140.0, 10.0), (250.0, 10.0), (250.0, 170.0), (130.0, 170.0)])
        site.roads_result = types.SimpleNamespace(
            sub_blocks=[b1, b2],
            road_lines=[LineString([(125.0, 0.0), (125.0, 180.0)])],
        )

        engine = PlacementEngine(site, self.library, self.config)
        buildings = engine.generate(PlacementConfig(typology="STREET_FRONT", target_floors=10))
        self.assertGreaterEqual(len(buildings), 2)

    def test_no_meridian_sections_on_shallow_edges(self) -> None:
        """М-секции не ставятся на горизонтальные/пологие фронты (< 30°)."""
        poly = Polygon([(0.0, 0.0), (220.0, 0.0), (200.0, 140.0), (0.0, 140.0)])
        site = Site(boundary=poly)
        compute_buildable_area(site, self.config)

        engine = PlacementEngine(site, self.library, self.config)
        buildings = engine.generate(PlacementConfig(typology="STREET_FRONT", target_floors=12))
        self.assertGreater(len(buildings), 0)

        for b in buildings:
            for sec in b.sections:
                ang = abs(sec.angle) % 180.0
                ang_h = min(ang, 180.0 - ang)
                if ang_h < 30.0:
                    self.assertFalse(
                        getattr(sec.section_type, "is_meridian", False),
                        f"М-секция {sec.section_type.id} поставлена под углом {sec.angle:.1f}°",
                    )


if __name__ == "__main__":
    unittest.main()
