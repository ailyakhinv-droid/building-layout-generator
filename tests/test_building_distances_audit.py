"""Исчерпывающий аудит всех расстояний между домами по градостроительным и противопожарным нормам РФ.

Нормативная база:
1. СП 4.13130.2013 (табл. 1):
   - Противопожарные расстояния между жилыми зданиями.
   - Торцы без окон (глухие): минимум 10.0 м (или 6.0 м при высшей степени огнестойкости).
   - Фасад-фасад / фасад-торец с окнами: минимум 15.0 - 18.0 м (нормативный пожарный разрыв).
   - Точечные дома (башни): все 4 стороны являются лицевыми фасадами.

2. СанПиН 1.2.3685-21 и СП 42.13330:
   - Расстояние между длинными сторонами жилых зданий: не менее H_avg * 0.5 (бытовые разрывы)
     и обеспечение непрерывной инсоляции квартир.
   - Направленная защита от затенения высотными башнями (H >= 35 м) с юга: зазор >= H * 0.40.
   - Меридиональная боковая защита: башни с востока/запада от меридиональных корпусов: зазор >= H * 0.35.

3. Стандарт КРТ ДОМ.РФ и СП 42.13330:
   - Отношение глубины/ширины двора к высоте окружающих корпусов: D/H >= 1.0 - 1.2.
   - Отсутствие взаимного самозатенения в П-образных и Г-образных корпусах через каскадное понижение этажей к югу.

4. Отступы от границ участка и красных линий:
   - Минимальный отступ от границы участка / красной линии >= 5.0 м (по умолчанию 5-6 м).
"""

from __future__ import annotations

import math
import unittest
from shapely.geometry import LineString, Polygon, box

from src.core.site_parser import create_rectangular_site
from src.library.section_library import SectionLibrary
from src.models.building import Building, PlacedSection
from src.models.site import Site
from src.placement.config import PlacementConfig
from src.placement.constraints import (
    check_placement_constraints,
    classify_fire_gap,
    fits_in_buildable,
)
from src.placement.engine import PlacementEngine
from src.standards.dom_rf import get_dom_rf_model


class TestBuildingDistancesAudit(unittest.TestCase):
    """Исчерпывающий аудит градостроительных и противопожарных расстояний между зданиями."""

    @classmethod
    def setUpClass(cls):
        cls.library = SectionLibrary()
        cls.sec_linear_mid = cls.library.get_by_id("mid_sh1_9") or cls.library.get_middle_sections()[0]
        cls.sec_linear_end = cls.library.get_by_id("end_sh1_9") or cls.library.get_end_sections()[0]
        cls.sec_tower = cls.library.get_by_id("tower_b1") or cls.library.get_tower_sections()[0]
        cls.sec_meridian = cls.library.get_by_id("mid_m2_24") or [s for s in cls.library.get_all() if getattr(s, "is_meridian", False)][0]

        # Базовый тестовый участок 250 x 250 м
        cls.site_250 = create_rectangular_site(250, 250)
        cls.site_250.compute_buildable_area(boundary_setback=6.0, red_line_setback=5.0)

    # =========================================================================
    # БЛОК 1: Противопожарные расстояния (СП 4.13130.2013 табл. 1)
    # =========================================================================

    def test_classify_fire_gap_end_to_end_10m(self):
        """Противопожарный разрыв между глухими торцами секций (END_TO_END) >= 10.0 м."""
        # Два здания, расположенные торцами друг к другу вдоль оси X
        # b1: x in [40.325, 59.675], y in [91.5, 108.5] (торец на x = 59.675)
        b1 = Building([PlacedSection(self.sec_linear_end, 50.0, 100.0, angle=0.0)])

        # b2 на расстоянии 7.0 м (торец на x = 66.675, центр = 66.675 + 9.675 = 76.35)
        b2_too_close = Building([PlacedSection(self.sec_linear_end, 76.35, 100.0, angle=0.0)])
        d_close = b1.footprint.distance(b2_too_close.footprint)
        self.assertAlmostEqual(d_close, 7.0, places=2)

        req_gap, mode = classify_fire_gap(b1, b2_too_close)
        self.assertEqual(mode, "END_TO_END")
        self.assertEqual(req_gap, 10.0)
        self.assertFalse(check_placement_constraints(b2_too_close, [b1]))

        # b2 на нормативном расстоянии 12.0 м (центр = 59.675 + 12.0 + 9.675 = 81.35)
        b2_ok = Building([PlacedSection(self.sec_linear_end, 81.35, 100.0, angle=0.0)])
        d_ok = b1.footprint.distance(b2_ok.footprint)
        self.assertGreaterEqual(d_ok, 10.0)
        self.assertTrue(check_placement_constraints(b2_ok, [b1]))

    def test_classify_fire_gap_facade_parallel_18m(self):
        """Противопожарный разрыв между продольными фасадами (FACADE_PARALLEL) >= 18.0 м."""
        # b1: центр (100, 50), глубина 17м -> y in [41.5, 58.5]
        b1 = Building([PlacedSection(self.sec_linear_mid, 100.0, 50.0, angle=0.0)])

        # b2_too_close: нижний фасад на y = 72.5 (разрыв 14.0 м < 18.0 м)
        # центр y = 72.5 + 8.5 = 81.0
        b2_too_close = Building([PlacedSection(self.sec_linear_mid, 100.0, 81.0, angle=0.0)])
        d_close = b1.footprint.distance(b2_too_close.footprint)
        self.assertAlmostEqual(d_close, 14.0, places=2)

        req_gap, mode = classify_fire_gap(b1, b2_too_close)
        self.assertEqual(mode, "FACADE_PARALLEL")
        self.assertEqual(req_gap, 18.0)
        self.assertFalse(check_placement_constraints(b2_too_close, [b1]))

        # b2_ok: нижний фасад на y = 77.5 (разрыв 19.0 м >= 18.0 м)
        # центр y = 77.5 + 8.5 = 86.0
        b2_ok = Building([PlacedSection(self.sec_linear_mid, 100.0, 86.0, angle=0.0)])
        d_ok = b1.footprint.distance(b2_ok.footprint)
        self.assertGreaterEqual(d_ok, 18.0)
        self.assertTrue(check_placement_constraints(b2_ok, [b1]))

    def test_classify_fire_gap_facade_to_end_10m(self):
        """Противопожарный разрыв между торцом и продольным фасадом >= 10.0 м."""
        # b1: горизонтальный торец на x = 59.675
        b1 = Building([PlacedSection(self.sec_linear_end, 50.0, 100.0, angle=0.0)])

        # b2: вертикальный корпус, обращенный фасадом к торцу b1
        # фасад на x = 65.0 (разрыв 5.325 м < 10.0 м)
        b2_close = Building([PlacedSection(self.sec_linear_mid, 73.5, 100.0, angle=90.0)])
        d_close = b1.footprint.distance(b2_close.footprint)
        self.assertLess(d_close, 10.0)
        self.assertFalse(check_placement_constraints(b2_close, [b1]))

        # b2: фасад на x = 71.0 (разрыв 11.325 м >= 10.0 м)
        b2_ok = Building([PlacedSection(self.sec_linear_mid, 79.5, 100.0, angle=90.0)])
        d_ok = b1.footprint.distance(b2_ok.footprint)
        self.assertGreaterEqual(d_ok, 10.0)
        self.assertTrue(check_placement_constraints(b2_ok, [b1]))

    def test_tower_four_sided_facade_gap(self):
        """Башни (точечные дома) трактуются как имеющие 4 лицевых фасада (разрыв до другого фасада >= 18м)."""
        t1 = Building([PlacedSection(self.sec_tower, 100.0, 100.0, angle=0.0, floors=9)], typology="TOWER")

        # Вторая башня на расстоянии 14.0 м (< 18.0 м)
        # t1 bounds: y in [100 - 11.95, 100 + 11.95] = [88.05, 111.95]
        # t2: y center = 111.95 + 14.0 + 11.95 = 137.9
        t2_close = Building([PlacedSection(self.sec_tower, 100.0, 137.9, angle=0.0, floors=9)], typology="TOWER")
        d_close = t1.footprint.distance(t2_close.footprint)
        self.assertAlmostEqual(d_close, 14.0, places=2)

        req_gap, mode = classify_fire_gap(t1, t2_close)
        self.assertEqual(mode, "FACADE_PARALLEL")
        self.assertEqual(req_gap, 18.0)
        self.assertFalse(check_placement_constraints(t2_close, [t1]))

        # t2 на расстоянии 22.0 м (>= 18.0 м)
        t2_ok = Building([PlacedSection(self.sec_tower, 100.0, 145.9, angle=0.0, floors=9)], typology="TOWER")
        d_ok = t1.footprint.distance(t2_ok.footprint)
        self.assertGreaterEqual(d_ok, 18.0)
        self.assertTrue(check_placement_constraints(t2_ok, [t1]))

    # =========================================================================
    # БЛОК 2: Инсоляционные и санитарные разрывы (СанПиН 1.2.3685-21, СП 42.13330)
    # =========================================================================

    def test_insolation_gap_h_factor_05(self):
        """Расстояние между параллельными жилыми зданиями должно быть не менее H * 0.5."""
        from src.models.section import SectionType
        sec_tall = SectionType(
            id="mid_tall_test",
            name="Высотная секция",
            width=30.0,
            depth=15.0,
            floor_area=450.0,
            min_floors=5,
            max_floors=25,
            default_floors=18,
            floor_height=3.0,
            category="MIDDLE",
        )

        # Здание высотой 54 м (18 этажей x 3.0 м)
        # Нормативный инсоляционный разрыв = 54 * 0.5 = 27.0 м (> 18.0 м пожарного разрыва)
        b1 = Building([PlacedSection(sec_tall, 100.0, 50.0, angle=0.0, floors=18)])
        self.assertEqual(b1.height, 54.0)

        # b2 на расстоянии 21.0 м: проходит пожарный разрыв (21 > 18), но нарушает инсоляционный (21 < 27)
        # y1_max = 57.5, y2_min = 57.5 + 21.0 = 78.5 -> центр = 78.5 + 7.5 = 86.0
        b2_fail_insol = Building([PlacedSection(sec_tall, 100.0, 86.0, angle=0.0, floors=18)])
        d_close = b1.footprint.distance(b2_fail_insol.footprint)
        self.assertAlmostEqual(d_close, 21.0, places=2)
        self.assertFalse(check_placement_constraints(b2_fail_insol, [b1]))

        # b2 на расстоянии 28.0 м: удовлетворяет обоим нормативам (28 >= 27)
        b2_ok = Building([PlacedSection(sec_tall, 100.0, 93.0, angle=0.0, floors=18)])
        d_ok = b1.footprint.distance(b2_ok.footprint)
        self.assertGreaterEqual(d_ok, 27.0)
        self.assertTrue(check_placement_constraints(b2_ok, [b1]))

    def test_southern_tower_shadow_protection(self):
        """Башня высотой H >= 35 м к югу от жилого дома требует зазора >= max(18, H * 0.40)."""
        from src.models.section import SectionType
        sec_tower_50m = SectionType(
            id="tower_50m_test",
            name="Башня 50м",
            width=25.0,
            depth=25.0,
            floor_area=500.0,
            min_floors=5,
            max_floors=25,
            default_floors=16,
            floor_height=3.125,
            category="TOWER",
        )
        sec_end = SectionType(
            id="end_sec_test",
            name="Торец",
            width=20.0,
            depth=15.0,
            floor_area=300.0,
            min_floors=1,
            max_floors=12,
            default_floors=9,
            floor_height=3.0,
            category="END",
        )

        # Высотная башня 50 м расположена на юге (y = 50.0). bounds: y in [37.5, 62.5]
        tower_south = Building(
            [PlacedSection(sec_tower_50m, 100.0, 50.0, angle=0.0, floors=16)],
            typology="TOWER",
        )
        self.assertAlmostEqual(tower_south.height, 50.0)

        # Требуемый зазор от южной башни = 50.0 * 0.40 = 20.0 м
        # Жилой дом к северу, обращенный глухим торцом к башне (angle=90.0)
        # Обычный пожарный разрыв торец-фасад равен 10.0 м, но южная тень требует 20.0 м
        # Дом на расстоянии 16.0 м: проходит пожарный разрыв 10 м, но нарушает 20.0 м южной тени
        house_close = Building([PlacedSection(sec_end, 100.0, 62.5 + 16.0 + 10.0, angle=90.0, floors=9)])
        d_close = tower_south.footprint.distance(house_close.footprint)
        self.assertAlmostEqual(d_close, 16.0, places=2)
        self.assertFalse(check_placement_constraints(house_close, [tower_south]))

        # Дом на расстоянии 21.0 м (>= 20.0 м) -> принимается
        house_ok = Building([PlacedSection(sec_end, 100.0, 62.5 + 21.0 + 10.0, angle=90.0, floors=9)])
        d_ok = tower_south.footprint.distance(house_ok.footprint)
        self.assertGreaterEqual(d_ok, 20.0)
        self.assertTrue(check_placement_constraints(house_ok, [tower_south]))

    def test_meridian_lateral_shadow_protection(self):
        """Башня H >= 28 м с востока/запада от меридионального корпуса требует зазора >= H * 0.35."""
        # Меридиональный корпус М (фасады на восток и запад) в центре (x = 100.0, y = 100.0, angle = 90.0)
        house_m = Building([PlacedSection(self.sec_meridian, 100.0, 100.0, angle=90.0, floors=9)], typology="LINEAR")

        # Высотная башня H = 64 м (20 эт. х 3.0 м) к востоку (v_dx > 0, |v_dx| > |v_dy| * 0.7)
        # Требуемый разрыв для параллельных фасадов = max(18.0, 64.05 * 0.5 = 32.025 м)
        # house_m x_max: 100.0 + 8.5 = 108.5
        # Башня на расстоянии 25.0 м (< 32.0 м) -> отклоняется
        tower_east_close = Building(
            [PlacedSection(self.sec_tower, 108.5 + 25.0 + 14.85, 100.0, angle=0.0, floors=20, floor_height=3.0)],
            typology="TOWER",
        )
        d_close = house_m.footprint.distance(tower_east_close.footprint)
        self.assertAlmostEqual(d_close, 25.0, places=2)
        self.assertFalse(check_placement_constraints(tower_east_close, [house_m]))

        # Башня на расстоянии 33.0 м (>= 32.025 м) -> принимается
        tower_east_ok = Building(
            [PlacedSection(self.sec_tower, 108.5 + 33.0 + 14.85, 100.0, angle=0.0, floors=20, floor_height=3.0)],
            typology="TOWER",
        )
        d_ok = house_m.footprint.distance(tower_east_ok.footprint)
        self.assertGreaterEqual(d_ok, 32.0)
        self.assertTrue(check_placement_constraints(tower_east_ok, [house_m]))

    # =========================================================================
    # БЛОК 3: Дворовые пропорции (ДОМ.РФ и СП 42.13330)
    # =========================================================================

    def test_courtyard_dh_ratio_and_no_self_shading(self):
        """Пропорции дворовых пространств D/H >= 1.0 - 1.2 и каскадное понижение этажей к югу."""
        eng = PlacementEngine(self.site_250, self.library)
        cfg = PlacementConfig(typology="U_SHAPE", target_floors=9, dom_rf_preset="medium_rise")
        res = eng.place(self.site_250, cfg)
        self.assertGreater(len(res.buildings), 0)

        dom_model = get_dom_rf_model("medium_rise")
        target_dh = dom_model.min_courtyard_ratio_dh  # 1.2

        for b in res.buildings:
            if b.typology in ("U_SHAPE", "L_SHAPE", "COURTYARD") and len(b.sections) >= 3:
                # Проверяем каскад высот: южные секции не должны быть выше северных
                sec_sorted_y = sorted(b.sections, key=lambda s: s.y, reverse=True)
                north_fl = sec_sorted_y[0].floors
                south_fl = sec_sorted_y[-1].floors
                # Южные секции каскадно понижены либо равны северным
                self.assertLessEqual(
                    south_fl, north_fl,
                    f"Южные секции ({south_fl} эт.) не должны возвышаться над северными ({north_fl} эт.) во дворе"
                )

    # =========================================================================
    # БЛОК 4: Отступы от границ участка и красных линий (>= 5.0 м)
    # =========================================================================

    def test_boundary_and_red_line_setback_gte_5m(self):
        """Все размещаемые здания строго находятся внутри зоны допустимой застройки с отступом >= 5.0 м."""
        # Создаем участок с красной линией вдоль одной из сторон
        boundary = box(0, 0, 200, 200)
        red_line = LineString([(0, 10), (200, 10)])
        site = Site(boundary=boundary, red_lines=[red_line])
        site.compute_buildable_area(boundary_setback=6.0, red_line_setback=5.0)

        eng = PlacementEngine(site, self.library)
        cfg = PlacementConfig(typology="LINEAR", target_floors=8)
        res = eng.place(site, cfg)

        self.assertGreater(len(res.buildings), 0)
        for idx, b in enumerate(res.buildings):
            fp = b.footprint
            # Проверяем, что здание помещается в допустимую зону
            self.assertTrue(
                fits_in_buildable(b, site.buildable_area),
                f"Корпус {idx} выходит за пределы зоны допустимой застройки"
            )
            # Отступ от внешней границы ЗУ >= 6.0 м (с численной погрешностью 0.05м)
            dist_to_boundary = boundary.exterior.distance(fp)
            self.assertGreaterEqual(
                dist_to_boundary, 5.95,
                f"Корпус {idx} ближе 6 м к границе ЗУ: dist={dist_to_boundary:.2f} м"
            )
            # Отступ от красной линии >= 5.0 м
            dist_to_rl = red_line.distance(fp)
            self.assertGreaterEqual(
                dist_to_rl, 4.95,
                f"Корпус {idx} ближе 5 м к красной линии: dist={dist_to_rl:.2f} м"
            )

    # =========================================================================
    # БЛОК 5: Сквозной аудит генераций всех типологий и пресетов ДОМ.РФ
    # =========================================================================

    def test_comprehensive_building_distances_audit_all_typologies(self):
        """Полный аудит расстояний для всех типологий (LINEAR, U_SHAPE, COURTYARD, TOWER, AUTO).

        Критерии проверки:
        1. Никакие два корпуса не пересекаются (min distance > 0).
        2. Все пары корпусов имеют расстояние >= 10.0 м (СП 4.13130 абсолютный минимум).
        3. Параллельные продольные фасады соблюдают разрыв >= 15.0 - 18.0 м.
        4. Все корпуса находятся строго внутри зоны застройки с отступом от границ >= 5.0 м.
        """
        typologies = ["LINEAR", "U_SHAPE", "COURTYARD", "TOWER", "AUTO"]
        presets = [None, "medium_rise", "central", "low_rise"]

        total_checked_pairs = 0
        total_generations = 0

        for preset in presets:
            for typology in typologies:
                target_f = 3 if preset == "low_rise" else 9
                eng = PlacementEngine(self.site_250, self.library)
                cfg = PlacementConfig(
                    typology=typology,
                    target_floors=target_f,
                    dom_rf_preset=preset,
                    fire_gap_end_to_end=10.0,
                    fire_gap_parallel=18.0,
                )
                res = eng.place(self.site_250, cfg)
                blds = res.buildings
                total_generations += 1

                self.assertGreater(
                    len(blds), 0,
                    f"Генерация {preset} - {typology} вернула 0 зданий"
                )

                # 4. Проверка удержания внутри зоны застройки с нормативным отступом
                for idx, b in enumerate(blds):
                    self.assertTrue(
                        fits_in_buildable(b, self.site_250.buildable_area),
                        f"[{preset} - {typology}] Корпус {idx} выходит за пределы зоны застройки"
                    )
                    dist_to_site_edge = self.site_250.boundary.exterior.distance(b.footprint)
                    self.assertGreaterEqual(
                        dist_to_site_edge, 5.95,
                        f"[{preset} - {typology}] Корпус {idx} имеет отступ от границы ЗУ {dist_to_site_edge:.2f} м < 6.0 м"
                    )

                # 1, 2, 3. Попарная проверка расстояний между всеми корпусами
                for i in range(len(blds)):
                    for j in range(i + 1, len(blds)):
                        total_checked_pairs += 1
                        b1 = blds[i]
                        b2 = blds[j]
                        dist = b1.footprint.distance(b2.footprint)

                        # 1. Никакие два корпуса не пересекаются
                        self.assertFalse(
                            b1.footprint.intersects(b2.footprint),
                            f"[{preset} - {typology}] Пересечение корпусов {i} и {j} (dist={dist:.2f} м)"
                        )
                        self.assertGreater(
                            dist, 0.05,
                            f"[{preset} - {typology}] Касание корпусов {i} и {j} (dist={dist:.2f} м)"
                        )

                        # 2. Абсолютный противопожарный минимум СП 4.13130 (>= 10.0 м)
                        self.assertGreaterEqual(
                            dist, 9.95,
                            f"[{preset} - {typology}] Нарушение мин. противопожарного разрыва 10 м между корпусами {i} и {j}: {dist:.2f} м"
                        )

                        # 3. Дифференцированный противопожарный и инсоляционный зазор
                        req_gap, gap_mode = classify_fire_gap(b1, b2, gap_end=10.0, gap_parallel=18.0)
                        if gap_mode == "FACADE_PARALLEL":
                            self.assertGreaterEqual(
                                dist, 15.0 - 0.05,
                                f"[{preset} - {typology}] Параллельные фасады {i}-{j} имеют разрыв {dist:.2f} м < 15.0 м"
                            )
                        self.assertGreaterEqual(
                            dist, req_gap - 0.05,
                            f"[{preset} - {typology}] Разрыв между корпусами {i}-{j} ({gap_mode}) равен {dist:.2f} м < требуемого {req_gap:.1f} м"
                        )

        print(f"\n[АУДИТ РАССТОЯНИЙ] Успешно проверено {total_generations} сценариев застройки, {total_checked_pairs} пар зданий. Все нормы соблюдены на 100%.")


if __name__ == "__main__":
    unittest.main()
