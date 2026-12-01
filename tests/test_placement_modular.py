"""Модульные тесты для декомпозированного пакета src.placement."""

import unittest
from shapely.geometry import Polygon, box

from src.models.site import Site
from src.library.section_library import SectionLibrary
from src.placement import (
    PlacementConfig,
    PlacementResult,
    PlacementEngine,
    angle_to_horizontal,
    analyze_front_profile,
    compute_row_positions,
    classify_fire_gap,
    check_placement_constraints,
    fits_in_buildable,
    clamp_section_floors,
    enforce_normative_limits,
    create_single_tower,
    generate_tower_layout,
    build_linear_local,
    generate_linear,
    transform_sections,
    get_solar_courtyard_angle,
    build_u_shape_local,
    build_l_shape_local,
    generate_u_shape_layout,
    generate_l_shape_layout,
    generate_mixed_layout,
)
import src.core.placement as core_placement


class TestPlacementModular(unittest.TestCase):
    """Тестирование декомпозиции и фасада подсистемы расстановки."""

    def setUp(self):
        self.library = SectionLibrary()
        self.poly = box(0, 0, 150, 100)
        self.site = Site(boundary=self.poly)
        self.site.compute_buildable_area(boundary_setback=6.0, red_line_setback=5.0)

    def test_facade_re_exports(self):
        """Проверка, что фасад src.core.placement сохраняет 100% совместимость."""
        self.assertIs(core_placement.PlacementEngine, PlacementEngine)
        self.assertIs(core_placement.PlacementConfig, PlacementConfig)
        self.assertIs(core_placement.PlacementResult, PlacementResult)
        self.assertIs(core_placement.angle_to_horizontal, angle_to_horizontal)
        self.assertIs(core_placement.analyze_front_profile, analyze_front_profile)
        self.assertIs(core_placement.classify_fire_gap, classify_fire_gap)
        self.assertIs(core_placement.fits_in_buildable, fits_in_buildable)

    def test_geometry_primitives(self):
        """Проверка функций пространственной геометрии."""
        self.assertEqual(angle_to_horizontal(0.0), 0.0)
        self.assertEqual(angle_to_horizontal(90.0), 90.0)
        self.assertEqual(angle_to_horizontal(180.0), 0.0)
        self.assertEqual(angle_to_horizontal(45.0), 45.0)

        prof = analyze_front_profile(self.poly)
        self.assertIn("dominant_lat_angle", prof)
        self.assertIn("dominant_mer_angle", prof)
        self.assertIn("primary_edge_angle", prof)

        rows = compute_row_positions(self.site.buildable_area, 0.0, 30.0, 15.0)
        self.assertGreater(len(rows), 0)

    def test_normative_limits(self):
        """Проверка высотного потолка и контроля нормативов."""
        m2 = self.library.get_by_id("mid_m2_24")
        clamped = clamp_section_floors(m2, 18, max_floors_from_h=10)
        self.assertEqual(clamped, 10)

    def test_engine_placement_typologies(self):
        """Проверка генерации расстановки через новый модульный PlacementEngine."""
        engine = PlacementEngine(self.site, self.library)

        for typo in ["AUTO", "LINEAR", "TOWER", "U_SHAPE", "L_SHAPE"]:
            cfg = PlacementConfig(typology=typo, target_floors=9)
            res = engine.place(self.site, cfg)
            self.assertIsInstance(res, PlacementResult)
            self.assertGreater(len(res.buildings), 0, f"Typology {typo} should generate buildings")
            self.assertGreater(res.footprint_area, 0.0)
            self.assertGreater(res.gfa, 0.0)
            self.assertLessEqual(res.bcr, 0.60)


if __name__ == "__main__":
    unittest.main()
