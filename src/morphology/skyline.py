"""Модуль высотной иерархии и композиции силуэта (Skyline & Massing Engine).

Реализует правила Стандарта ДОМ.РФ:
1. Высотная иерархия (правило 80/20): ~80% фоновая комфортная этажность (5-9 эт.),
   не более 15% (среднеэтажная модель) или 25% (центральная модель) под высотными доминантами.
2. Размещение доминант на северных / северо-восточных углах квартала:
   тень от высотных объемов падает наружу квартала на улицу, сохраняя инсоляцию приватного двора.
3. Соблюдение комфортных пропорций двора D/H >= 1.2 (среднеэтажная) и D/H >= 1.0 (центральная)
   с каскадным понижением южных корпусов и крыльев к югу.
"""

from __future__ import annotations

import math
from typing import Sequence

from shapely.geometry import Point, Polygon
from src.models.building import Building, PlacedSection
from src.standards.dom_rf import DomRfModelConfig, get_dom_rf_model


def find_best_accent_positions(
    block_poly: Polygon,
    corners: Sequence[dict] | None = None,
) -> list[tuple[float, float]]:
    """Найти оптимальные точки для размещения высотных доминант (северные и северо-восточные углы).

    Тень от северных и северо-восточных доминант падает на улицу и перекрестки за пределами
    квартала, защищая приватный двор от затенения и эффекта колодца.
    """
    if not block_poly or block_poly.is_empty:
        return []

    c_pt = block_poly.centroid
    candidates: list[tuple[float, float]] = []

    if corners:
        for c in corners:
            pt = c.get("vertex") if isinstance(c, dict) else c
            if pt:
                candidates.append((float(pt[0]), float(pt[1])))
    else:
        coords = list(block_poly.exterior.coords)[:-1]
        candidates = [(float(x), float(y)) for x, y in coords]

    if not candidates:
        return [(c_pt.x, c_pt.y)]

    minx, miny, maxx, maxy = block_poly.bounds
    scale = max(1.0, max(maxx - minx, maxy - miny))

    # Сортируем углы по приоритету:
    # 1. Северная сторона (максимальный dy): тени падают на север (наружу квартала).
    # 2. Северо-восточный угол (положительный dx при dy >= -0.1): утренние и вечерние тени
    #    падают в створе улиц и перекрестков, не закрывая южную инсоляцию двора.
    # 3. Удаление от центра (dist): акцент на внешних перекрестках/углах.
    def priority(pt: tuple[float, float]) -> float:
        dy = (pt[1] - c_pt.y) / scale
        dx = (pt[0] - c_pt.x) / scale
        dist = math.hypot(pt[0] - c_pt.x, pt[1] - c_pt.y) / scale

        east_bonus = dx * 0.8 if dy >= -0.1 else -abs(dx) * 0.5
        return dy * 3.0 + east_bonus + dist * 0.5

    candidates.sort(key=priority, reverse=True)
    return candidates


def apply_skyline_hierarchy(
    buildings: list[Building],
    model_config: DomRfModelConfig | str | None = None,
    block_poly: Polygon | None = None,
) -> list[Building]:
    """Применить высотную иерархию (правило ДОМ.РФ 80/20) к ансамблю зданий.

    - ~80% жилой площади/пятна застройки приводятся к базовой этажности (5-9 эт.).
    - Не более 15% (для среднеэтажной модели) или 25% (для центральной модели) под высотными доминантами.
    - Доминанты размещаются на северных / северо-восточных углах и поднимаются до accent_floors_max
      (до 14 эт. для medium_rise, до 25 эт. для central).
    """
    if not buildings:
        return buildings

    if isinstance(model_config, str):
        cfg = get_dom_rf_model(model_config)
    else:
        cfg = model_config or get_dom_rf_model("medium_rise")

    base_f_min = cfg.base_floors_min
    base_f_max = cfg.base_floors_max
    accent_f_max = cfg.accent_floors_max
    max_accent_share = cfg.max_accent_share

    # Собираем все секции
    all_secs_with_meta: list[tuple[int, int, PlacedSection]] = []
    for b_idx, b in enumerate(buildings):
        for s_idx, s in enumerate(b.sections):
            all_secs_with_meta.append((b_idx, s_idx, s))

    if not all_secs_with_meta:
        return buildings

    # Центроид и габариты для определения северной / северо-восточной стороны
    if block_poly and not block_poly.is_empty:
        c_x, c_y = block_poly.centroid.x, block_poly.centroid.y
        minx, miny, maxx, maxy = block_poly.bounds
    else:
        xs = [s.x for _, _, s in all_secs_with_meta]
        ys = [s.y for _, _, s in all_secs_with_meta]
        minx, maxx = min(xs), max(xs)
        miny, maxy = min(ys), max(ys)
        c_x, c_y = (minx + maxx) / 2.0, (miny + maxy) / 2.0

    scale = max(1.0, max(maxx - minx, maxy - miny))

    # Считаем площадь пятна застройки секций
    def get_sec_footprint_area(s: PlacedSection) -> float:
        try:
            fp = s.footprint
            if fp and not fp.is_empty:
                return float(fp.area)
        except Exception:
            pass
        return float(getattr(s.section_type, "floor_area", 400.0) or 400.0)

    total_footprint_area = sum(get_sec_footprint_area(s) for _, _, s in all_secs_with_meta)
    max_allowed_accent_area = total_footprint_area * max_accent_share

    # Оценка приоритета секций на роль доминанты:
    # Северные фланги (dy > 0), предпочтение северо-востоку (dx > 0) и торцевым/угловым секциям
    def section_accent_priority(item: tuple[int, int, PlacedSection]) -> float:
        b_idx, s_idx, s = item
        dy = (s.y - c_y) / scale
        dx = (s.x - c_x) / scale
        dist = math.hypot(s.x - c_x, s.y - c_y) / scale

        # Торцевые секции корпусов имеют приоритет для силуэтной башни
        b_len = len(buildings[b_idx].sections)
        is_corner_or_end = (s_idx == 0 or s_idx == b_len - 1)
        end_bonus = 0.4 if is_corner_or_end else 0.0

        east_bonus = dx * 0.8 if dy >= -0.1 else -abs(dx) * 0.5
        return dy * 3.0 + east_bonus + dist * 0.5 + end_bonus

    sorted_candidates = sorted(all_secs_with_meta, key=section_accent_priority, reverse=True)

    # Строгий отбор доминант: не более max_accent_share (15% или 25%)
    accent_keys: set[tuple[int, int]] = set()
    current_accent_area = 0.0

    for b_idx, s_idx, s in sorted_candidates:
        sec_area = get_sec_footprint_area(s)
        if current_accent_area + sec_area <= max_allowed_accent_area + 1e-4:
            accent_keys.add((b_idx, s_idx))
            current_accent_area += sec_area

    # Формируем калиброванные здания
    new_buildings: list[Building] = []
    for b_idx, b in enumerate(buildings):
        new_b_secs: list[PlacedSection] = []
        for s_idx, s in enumerate(b.sections):
            sec_type = s.section_type
            min_f = getattr(sec_type, "min_floors", 1) or 1
            max_f = getattr(sec_type, "max_floors", 75) or 75

            if (b_idx, s_idx) in accent_keys:
                # Доминанта: акцентная этажность ДОМ.РФ (до 14 эт. для medium_rise, до 25 эт. для central)
                target_f = min(max_f, max(min_f, accent_f_max))
            else:
                # Фоновая рядовая секция: комфортная базовая этажность (5-9 эт.)
                orig_f = s.floors if s.floors > 0 else getattr(sec_type, "default_floors", base_f_max)
                clamped_base_f = min(base_f_max, max(base_f_min, orig_f))
                target_f = min(max_f, max(min_f, clamped_base_f))

            new_b_secs.append(
                PlacedSection(
                    section_type=sec_type,
                    x=s.x,
                    y=s.y,
                    angle=s.angle,
                    floors=target_f,
                    is_flipped=s.is_flipped,
                    floor_height=s.floor_height,
                    ground_floor_height=s.ground_floor_height,
                )
            )

        new_buildings.append(Building(sections=new_b_secs, typology=getattr(b, "typology", "LINEAR")))

    return new_buildings


def enforce_courtyard_dh_ratio(
    buildings: list[Building],
    min_dh_ratio: float | None = None,
    floor_height: float = 3.0,
    model_config: DomRfModelConfig | str | None = None,
) -> list[Building]:
    """Проверить и скорректировать этажность южных крыльев под пропорции двора D/H.

    - Стандартное соотношение: D/H >= 1.2 для среднеэтажной модели, D/H >= 1.0 для центральной.
    - Если южные корпуса создают затенение двора (D/H < 1.2 / 1.0), их этажность каскадно
      понижается к югу.
    """
    if not buildings:
        return buildings

    if min_dh_ratio is not None:
        target_dh = float(min_dh_ratio)
    elif model_config is not None:
        cfg = get_dom_rf_model(model_config) if isinstance(model_config, str) else model_config
        target_dh = float(cfg.min_courtyard_ratio_dh)
    else:
        target_dh = 1.2

    # Если только одно здание, проверяем внутренний каскад его крыльев с севера на юг
    if len(buildings) < 2:
        calibrated: list[Building] = []
        for b in buildings:
            sec_ys = [s.y for s in b.sections]
            if not sec_ys:
                calibrated.append(b)
                continue
            max_y = max(sec_ys)
            min_y = min(sec_ys)
            if max_y - min_y < 12.0:
                calibrated.append(b)
                continue

            new_secs: list[PlacedSection] = []
            for s in b.sections:
                min_f = getattr(s.section_type, "min_floors", 1) or 1
                y_offset = max_y - s.y
                steps = int(y_offset // 15.0)
                new_f = max(min_f, s.floors - steps)
                new_secs.append(
                    PlacedSection(
                        section_type=s.section_type,
                        x=s.x,
                        y=s.y,
                        angle=s.angle,
                        floors=new_f,
                        is_flipped=s.is_flipped,
                        floor_height=s.floor_height,
                        ground_floor_height=s.ground_floor_height,
                    )
                )
            calibrated.append(Building(sections=new_secs, typology=getattr(b, "typology", "LINEAR")))
        return calibrated

    # Обрабатываем корпуса с севера на юг, чтобы каскад высот шёл вниз к югу
    indexed_buildings = list(enumerate(buildings))
    indexed_buildings.sort(key=lambda item: item[1].footprint.centroid.y, reverse=True)

    calibrated_map: dict[int, Building] = {}

    for orig_idx, b in indexed_buildings:
        c_b = b.footprint.centroid
        b_bounds = b.footprint.bounds

        # Находим северных соседей (уже откалиброванных либо исходных северных)
        north_neighbors: list[tuple[Building, float]] = []
        for other_idx, other in indexed_buildings:
            if other_idx == orig_idx:
                continue
            c_other = other.footprint.centroid
            # other расположен севернее b
            if c_other.y > c_b.y + 8.0:
                o_bounds = other.footprint.bounds
                # Проверяем створы/горизонтальное перекрытие тени
                x_overlap = min(b_bounds[2], o_bounds[2]) - max(b_bounds[0], o_bounds[0])
                if x_overlap > -30.0:
                    effective_other = calibrated_map.get(other_idx, other)
                    dist = b.footprint.distance(other.footprint)
                    north_neighbors.append((effective_other, dist))

        eff_fh = floor_height if (floor_height and floor_height > 0) else 3.0

        if north_neighbors:
            # Ближайший северный сосед определяет ширину двора D
            closest_other, d_courtyard = min(north_neighbors, key=lambda item: item[1])
            d_courtyard = max(5.0, d_courtyard)

            # Максимально допустимая высота южного корпуса H <= D / target_dh
            max_allowed_h = d_courtyard / max(0.5, target_dh)
            max_allowed_floors = max(4, int((max_allowed_h + 1e-4) // eff_fh))

            # Каскад: южный корпус не должен возвышаться над северным соседом двора
            max_allowed_floors = min(max_allowed_floors, closest_other.floors)
        else:
            max_allowed_floors = b.floors

        # Проверяем секции корпуса на внутренний каскад с севера на юг
        sec_ys = [s.y for s in b.sections]
        max_y = max(sec_ys) if sec_ys else c_b.y
        min_y = min(sec_ys) if sec_ys else c_b.y
        has_ns_span = (max_y - min_y) >= 12.0

        if has_ns_span:
            north_base_fl = min(s.floors for s in b.sections if s.y >= max_y - 12.0)
            max_allowed_floors = min(max_allowed_floors, north_base_fl)

        new_secs: list[PlacedSection] = []
        for s in b.sections:
            min_f = getattr(s.section_type, "min_floors", 1) or 1
            if has_ns_span:
                # Каскадное понижение к югу
                y_offset = max_y - s.y
                steps = int(y_offset // 15.0)
                sec_target_floors = max(min_f, max_allowed_floors - steps)
            else:
                sec_target_floors = max_allowed_floors

            new_f = max(min_f, min(s.floors, sec_target_floors))
            new_secs.append(
                PlacedSection(
                    section_type=s.section_type,
                    x=s.x,
                    y=s.y,
                    angle=s.angle,
                    floors=new_f,
                    is_flipped=s.is_flipped,
                    floor_height=s.floor_height,
                    ground_floor_height=s.ground_floor_height,
                )
            )

        calibrated_map[orig_idx] = Building(
            sections=new_secs,
            typology=getattr(b, "typology", "LINEAR"),
        )

    return [calibrated_map[i] for i in range(len(buildings))]
