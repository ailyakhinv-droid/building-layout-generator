"""Модуль формирования уличного фронта и замыкания углов (Street-Wall & Corner Engine).

Реализует градостроительные принципы Стандарта ДОМ.РФ:
1. Выравнивание фасадов зданий строго вдоль красных линий улично-дорожной сети (Street-Wall Alignment).
2. Замыкание углов квартала (Corner Prominence) на перекрестках улиц (вершины с углом 60°-120°).
3. Ориентация дворовых пространств внутрь квартала (защита от шума и пыли магистралей).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Sequence

from shapely.affinity import rotate, translate
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.geometry.polygon import orient

from src.models.building import Building, PlacedSection
from src.models.section import SectionType


@dataclass
class StreetEdge:
    """Сегмент уличного фронта квартала."""

    start: tuple[float, float]
    end: tuple[float, float]
    length: float
    angle_deg: float
    inward_normal: tuple[float, float]  # Вектор нормали, направленный внутрь квартала
    line: LineString
    is_primary: bool = False

    @property
    def midpoint(self) -> tuple[float, float]:
        """Середина уличного ребра."""
        return ((self.start[0] + self.end[0]) / 2.0, (self.start[1] + self.end[1]) / 2.0)

    @property
    def tangent(self) -> tuple[float, float]:
        """Единичный касательный вектор вдоль уличного ребра (start -> end)."""
        dx = self.end[0] - self.start[0]
        dy = self.end[1] - self.start[1]
        l = math.hypot(dx, dy)
        if l < 1e-6:
            return (1.0, 0.0)
        return (round(dx / l, 4), round(dy / l, 4))


def extract_street_frontages(
    block_poly: Polygon | MultiPolygon,
    road_polygon: Polygon | MultiPolygon | None = None,
    road_centerlines: Sequence[LineString] | None = None,
    min_length: float = 15.0,
) -> list[StreetEdge]:
    """Извлечь уличные ребра урбан-блока с определением направления внутрь квартала.

    Устойчиво работает с полигонами сложной формы (L-, П-, C-образные кварталы,
    полигоны с вырезами и MultiPolygon). Для каждого уличного ребра определяет
    нормаль, строго направленную внутрь тела полигона квартала.
    """
    if not block_poly or block_poly.is_empty:
        return []

    # Поддержка как единичного Polygon, так и MultiPolygon
    polys: list[Polygon] = []
    if isinstance(block_poly, MultiPolygon):
        polys = [p for p in block_poly.geoms if not p.is_empty and isinstance(p, Polygon)]
    elif isinstance(block_poly, Polygon):
        polys = [block_poly]
    else:
        return []

    edges: list[StreetEdge] = []

    for raw_poly in polys:
        # Нормализуем ориентацию полигона (exterior ring строго CCW)
        poly = orient(raw_poly, sign=1.0)
        coords = list(poly.exterior.coords)
        if len(coords) < 4:
            continue

        rep_pt = poly.representative_point()

        for i in range(len(coords) - 1):
            p1, p2 = coords[i], coords[i + 1]
            dx = p2[0] - p1[0]
            dy = p2[1] - p1[1]
            length = math.hypot(dx, dy)
            if length < min_length:
                continue

            line = LineString([p1, p2])
            mid_x = (p1[0] + p2[0]) / 2.0
            mid_y = (p1[1] + p2[1]) / 2.0
            mid_pt = Point(mid_x, mid_y)

            # Проверка близости к дорожной сети (по расстоянию от середины ребра до дороги)
            is_street = True
            if road_polygon is not None and not road_polygon.is_empty:
                d_road = mid_pt.distance(road_polygon)
                is_street = d_road <= 25.0
            elif road_centerlines:
                d_min = min((mid_pt.distance(cl) for cl in road_centerlines), default=999.0)
                is_street = d_min <= 35.0

            if not is_street:
                continue

            # Угол линии в градусах [0, 180)
            ang_deg = math.degrees(math.atan2(dy, dx)) % 180.0

            # Для CCW-полигона внутренняя нормаль ориентирована влево (-dy, dx)
            # Внешняя нормаль ориентирована вправо (dy, -dx)
            nx_left, ny_left = -dy / length, dx / length
            nx_right, ny_right = dy / length, -dx / length

            # Проверяем принадлежность внутренней точке полигона с адаптивным шагом
            inward_n = None
            for test_dist in (0.5, 1.0, 2.0, 5.0):
                test_pt_left = Point(mid_x + nx_left * test_dist, mid_y + ny_left * test_dist)
                test_pt_right = Point(mid_x + nx_right * test_dist, mid_y + ny_right * test_dist)

                if poly.contains(test_pt_left):
                    inward_n = (nx_left, ny_left)
                    break
                elif poly.contains(test_pt_right):
                    inward_n = (nx_right, ny_right)
                    break

            if inward_n is None:
                # В полигоне сложной формы (тонкие перешейки / острые углы)
                # используем вектор в сторону гарантированной внутренней точки (representative_point)
                to_rep_x = rep_pt.x - mid_x
                to_rep_y = rep_pt.y - mid_y
                dot_left = nx_left * to_rep_x + ny_left * to_rep_y
                inward_n = (nx_left, ny_left) if dot_left > 0 else (nx_right, ny_right)

            edges.append(
                StreetEdge(
                    start=p1,
                    end=p2,
                    length=round(length, 2),
                    angle_deg=round(ang_deg, 2),
                    inward_normal=(round(inward_n[0], 4), round(inward_n[1], 4)),
                    line=line,
                )
            )

    if edges:
        # Самое длинное ребро помечаем как основное
        longest = max(edges, key=lambda e: e.length)
        longest.is_primary = True

    return edges


def align_building_to_street(
    building: Building,
    street_edge: StreetEdge,
    setback_m: float = 4.0,
    block_poly: Polygon | MultiPolygon | None = None,
) -> Building:
    """Выровнять корпус параллельно линии улицы со строгим нормативным отступом без заступа за границу.

    1. Поворачивает корпус параллельно направлению линии улицы.
    2. Вычисляет точное минимальное расстояние от фасадов здания до бесконечной прямой
       уличного фронта вдоль внутренней нормали.
    3. Сдвигает здание вдоль внутренней нормали строго на требуемый отступ setback_m,
       гарантируя, что ни одна точка здания не выступает за красную линию.
    4. Если передан block_poly, при необходимости выполняет продольную корректировку
       вдоль улицы для удержания здания в границах допустимой застройки.
    """
    if not building.sections:
        return building

    fp = building.footprint
    c_b = fp.centroid

    # 1. Поворот: определяем целевой угол ребра улицы
    target_angle = street_edge.angle_deg % 180.0
    sec0 = building.sections[0]

    # Минимальный угол доворота в диапазоне [-90°, 90°] для идеального параллельного выравнивания
    angle_diff = ((target_angle - (sec0.angle % 180.0) + 90.0) % 180.0) - 90.0

    rad = math.radians(angle_diff)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    # Поворачиваем секции относительно центроида здания
    temp_sections: list[PlacedSection] = []
    for s in building.sections:
        rx = s.x - c_b.x
        ry = s.y - c_b.y
        rot_x = rx * cos_a - ry * sin_a
        rot_y = rx * sin_a + ry * cos_a
        new_ang = (s.angle + angle_diff) % 360.0

        temp_sections.append(
            PlacedSection(
                section_type=s.section_type,
                x=round(c_b.x + rot_x, 4),
                y=round(c_b.y + rot_y, 4),
                angle=round(new_ang, 2),
                floors=s.floors,
                is_flipped=s.is_flipped,
                floor_height=s.floor_height,
                ground_floor_height=s.ground_floor_height,
            )
        )

    temp_b = Building(sections=temp_sections, typology=getattr(building, "typology", "LINEAR"))
    temp_fp = temp_b.footprint

    # 2. Вычисляем точный сдвиг: расстояние от повернутого контура до линии улицы вдоль нормали
    nx, ny = street_edge.inward_normal
    n_len = math.hypot(nx, ny)
    if n_len > 1e-6:
        nx, ny = nx / n_len, ny / n_len

    p1 = street_edge.start

    # Извлекаем все координаты контура (поддерживает Polygon и MultiPolygon)
    coords: list[tuple[float, float]] = []
    if temp_fp.geom_type == "Polygon":
        coords = list(temp_fp.exterior.coords)
    elif temp_fp.geom_type == "MultiPolygon":
        coords = [pt for poly in temp_fp.geoms for pt in poly.exterior.coords]
    else:
        coords = list(temp_fp.envelope.exterior.coords)

    if coords:
        # Точное знаковое расстояние вдоль нормали от прямой улицы:
        # dist > 0: точка находится внутри квартала (за линией улицы)
        # dist < 0: заступ за красную линию на улицу
        min_signed_dist = min((x - p1[0]) * nx + (y - p1[1]) * ny for x, y in coords)
    else:
        min_signed_dist = temp_fp.distance(street_edge.line)

    # Сдвиг вдоль нормали, чтобы минимальное расстояние стало строго равным setback_m
    delta_n = setback_m - min_signed_dist
    shift_x = nx * delta_n
    shift_y = ny * delta_n

    # 3. Дополнительная проверка удержания в границах квартала (если block_poly передан)
    if block_poly is not None and not block_poly.is_empty:
        cand_secs = [
            PlacedSection(
                section_type=s.section_type,
                x=round(s.x + shift_x, 4),
                y=round(s.y + shift_y, 4),
                angle=s.angle,
                floors=s.floors,
                is_flipped=s.is_flipped,
                floor_height=s.floor_height,
                ground_floor_height=s.ground_floor_height,
            )
            for s in temp_sections
        ]
        cand_b = Building(sections=cand_secs, typology=getattr(building, "typology", "LINEAR"))
        cand_fp = cand_b.footprint

        if not block_poly.contains(cand_fp):
            # Продольный единичный вектор вдоль линии улицы
            dx_edge = street_edge.end[0] - street_edge.start[0]
            dy_edge = street_edge.end[1] - street_edge.start[1]
            l_edge = math.hypot(dx_edge, dy_edge)
            if l_edge > 1e-4:
                tx, ty = dx_edge / l_edge, dy_edge / l_edge
                best_nudge = 0.0
                best_overlap = cand_fp.intersection(block_poly).area
                for nudge_d in (-2.0, 2.0, -4.0, 4.0, -8.0, 8.0, -12.0, 12.0):
                    test_fp = translate(cand_fp, xoff=tx * nudge_d, yoff=ty * nudge_d)
                    if block_poly.contains(test_fp):
                        best_nudge = nudge_d
                        break
                    overlap = test_fp.intersection(block_poly).area
                    if overlap > best_overlap:
                        best_overlap = overlap
                        best_nudge = nudge_d

                if best_nudge != 0.0:
                    shift_x += tx * best_nudge
                    shift_y += ty * best_nudge

    final_sections: list[PlacedSection] = []
    for s in temp_sections:
        final_sections.append(
            PlacedSection(
                section_type=s.section_type,
                x=round(s.x + shift_x, 4),
                y=round(s.y + shift_y, 4),
                angle=s.angle,
                floors=s.floors,
                is_flipped=s.is_flipped,
                floor_height=s.floor_height,
                ground_floor_height=s.ground_floor_height,
            )
        )

    return Building(sections=final_sections, typology=getattr(building, "typology", "LINEAR"))


def orient_courtyard_inward(
    building: Building,
    block_poly: Polygon | MultiPolygon,
    street_edge: StreetEdge | None = None,
) -> Building:
    """Ориентировать П- или Г-образный двор внутрь приватного пространства квартала (от улицы к центроиду блока).

    Защищает дворовое пространство от шума, загазованности и пыли уличной магистрали:
    - Контур здания разворачивается основанием (street-wall) наружу к улице,
    - Раскрытие дворового кармана направляется строго во внутреннее пространство квартала.
    """
    typology = getattr(building, "typology", "").upper()
    if not building.sections or len(building.sections) < 3:
        return building

    # Центроид основания и центроид всего корпуса
    fp = building.footprint
    c_b = fp.centroid

    # 1. Вектор направления раскрытия двора
    # Для П- и Г-образных корпусов вычисляем центроид выемки (дворовой каверны)
    # разности выпуклой оболочки и контура самого здания
    hull = fp.convex_hull
    cavity = hull.difference(fp)

    if typology in ("U_SHAPE", "L_SHAPE") or cavity.area >= 20.0:
        if cavity.area >= 10.0:
            c_cavity = cavity.centroid
            open_dx = c_cavity.x - c_b.x
            open_dy = c_cavity.y - c_b.y
        else:
            # Fallback: по крайним секциям крыльев
            wing_ends = [building.sections[0], building.sections[-1]]
            wing_mid_x = (wing_ends[0].x + wing_ends[1].x) / 2.0
            wing_mid_y = (wing_ends[0].y + wing_ends[1].y) / 2.0
            open_dx = wing_mid_x - c_b.x
            open_dy = wing_mid_y - c_b.y
    else:
        return building

    # 2. Целевой вектор "внутрь двора" (от улицы к центроиду/ядру блока)
    if street_edge is not None:
        target_dx, target_dy = street_edge.inward_normal
    else:
        c_block = block_poly.centroid
        if not block_poly.contains(c_block):
            rep_pt = block_poly.representative_point()
            target_dx = rep_pt.x - c_b.x
            target_dy = rep_pt.y - c_b.y
        else:
            target_dx = c_block.x - c_b.x
            target_dy = c_block.y - c_b.y

    # 3. Скалярное произведение: если < 0, двор раскрыт наружу (на улицу),
    # требуется разворот на 180°
    dot = open_dx * target_dx + open_dy * target_dy
    if dot >= 0:
        return building  # Двор уже раскрыт внутрь приватной зоны

    # Поворот на 180° вокруг центроида здания
    new_sections: list[PlacedSection] = []
    for s in building.sections:
        dx = s.x - c_b.x
        dy = s.y - c_b.y
        new_sections.append(
            PlacedSection(
                section_type=s.section_type,
                x=round(c_b.x - dx, 4),
                y=round(c_b.y - dy, 4),
                angle=round((s.angle + 180.0) % 360.0, 2),
                floors=s.floors,
                is_flipped=s.is_flipped,
                floor_height=s.floor_height,
                ground_floor_height=s.ground_floor_height,
            )
        )

    return Building(sections=new_sections, typology=typology if typology else "U_SHAPE")


def detect_block_corners(
    block_poly: Polygon | MultiPolygon,
    min_angle_deg: float = 60.0,
    max_angle_deg: float = 120.0,
    min_edge_length: float = 10.0,
) -> list[dict[str, Any]]:
    """Найти выраженные углы перекрестков квартала (для размещения угловых секций и доминант).

    Обнаруживает выпуклые вершины квартала на пересечении двух уличных фронтов
    с углом поворота в диапазоне 60°-120°. Исключает внутренние западающие углы
    (дворовые выемки) и вычисляет биссектрису, направленную строго внутрь блока.
    """
    if not block_poly or block_poly.is_empty:
        return []

    polys: list[Polygon] = []
    if isinstance(block_poly, MultiPolygon):
        polys = [p for p in block_poly.geoms if not p.is_empty and isinstance(p, Polygon)]
    elif isinstance(block_poly, Polygon):
        polys = [block_poly]
    else:
        return []

    corners: list[dict[str, Any]] = []

    for raw_poly in polys:
        # Нормализуем ориентацию полигона (exterior ring строго против часовой стрелки CCW)
        poly = orient(raw_poly, sign=1.0)
        coords = list(poly.exterior.coords)
        n = len(coords) - 1
        if n < 3:
            continue

        for i in range(n):
            p_prev = coords[(i - 1 + n) % n]
            p_curr = coords[i]
            p_next = coords[(i + 1) % n]

            # Векторы сторон от текущей вершины
            v1_x = p_prev[0] - p_curr[0]
            v1_y = p_prev[1] - p_curr[1]
            v2_x = p_next[0] - p_curr[0]
            v2_y = p_next[1] - p_curr[1]

            len1 = math.hypot(v1_x, v1_y)
            len2 = math.hypot(v2_x, v2_y)

            # Проверяем минимальную длину примыкающих сторон
            if len1 < min_edge_length or len2 < min_edge_length:
                continue

            # Векторы обхода вдоль контура:
            # e_in: входящее ребро (p_prev -> p_curr)
            # e_out: исходящее ребро (p_curr -> p_next)
            e_in_x, e_in_y = -v1_x, -v1_y
            e_out_x, e_out_y = v2_x, v2_y

            # 2D псевдоскалярное (косое) произведение для определения выпуклости
            cross_z = e_in_x * e_out_y - e_in_y * e_out_x

            # Для CCW-контура поворот налево (cross_z > 0) означает ВЫПУКЛЫЙ угол (уличный перекресток).
            # Поворот направо (cross_z <= 0) означает западающий внутренний угол (двор / каверна).
            if cross_z <= 0.0:
                continue

            # Внутренний угол между сторонами
            dot = (v1_x * v2_x + v1_y * v2_y) / (len1 * len2)
            dot = max(-1.0, min(1.0, dot))
            interior_angle = math.degrees(math.acos(dot))

            # Углы перекрестков улиц (в диапазоне 60°-120°, норматив для Т- и Х-образных перекрестков)
            if min_angle_deg <= interior_angle <= max_angle_deg:
                # Единичные направляющие векторов к соседним вершинам
                u1_x, u1_y = v1_x / len1, v1_y / len1
                u2_x, u2_y = v2_x / len2, v2_y / len2

                # Биссектриса угла: сумма единичных векторов u1 + u2
                bis_x = u1_x + u2_x
                bis_y = u1_y + u2_y
                bis_len = math.hypot(bis_x, bis_y)

                if bis_len > 1e-4:
                    bis_dir = (bis_x / bis_len, bis_y / bis_len)
                else:
                    bis_dir = (0.0, 1.0)

                # Проверяем, чтобы биссектриса гарантированно смотрела внутрь полигона
                test_pt = Point(p_curr[0] + bis_dir[0] * 1.0, p_curr[1] + bis_dir[1] * 1.0)
                if not poly.contains(test_pt):
                    # Если полигон не содержит точку, пробуем инвертировать или проверить меньший шаг
                    test_pt_rev = Point(p_curr[0] - bis_dir[0] * 1.0, p_curr[1] - bis_dir[1] * 1.0)
                    if poly.contains(test_pt_rev):
                        bis_dir = (-bis_dir[0], -bis_dir[1])

                # Угол направления биссектрисы
                bis_angle = math.degrees(math.atan2(bis_dir[1], bis_dir[0])) % 360.0

                corners.append({
                    "vertex": (round(p_curr[0], 4), round(p_curr[1], 4)),
                    "angle_deg": round(interior_angle, 1),
                    "turn_angle_deg": round(180.0 - interior_angle, 1),
                    "inward_bisector": (round(bis_dir[0], 4), round(bis_dir[1], 4)),
                    "bisector_angle_deg": round(bis_angle, 1),
                    "index": i,
                    "is_convex": True,
                    "incoming_edge_length": round(len1, 2),
                    "outgoing_edge_length": round(len2, 2),
                    "corner_type": "RIGHT" if abs(interior_angle - 90.0) <= 5.0 else ("ACUTE" if interior_angle < 85.0 else "OBTUSE"),
                })

    return corners


def place_corner_building(
    corner: dict[str, Any],
    section_type: SectionType,
    floors: int = 12,
    setback_m: float = 4.0,
) -> Building:
    """Создать угловую секцию/доминанту, размещенную в углу квартала со строгим отступом без заступа."""
    vx, vy = corner["vertex"]
    bx, by = corner["inward_bisector"]

    # Рассчитываем точный геометрический отступ вдоль биссектрисы:
    # Создаем тестовый контур в точке (0, 0) и находим его проекции
    angle = corner.get("bisector_angle_deg", 0.0)
    test_fp = section_type.create_footprint(0.0, 0.0, angle=angle)
    coords = list(test_fp.exterior.coords) if hasattr(test_fp, "exterior") else []

    if coords:
        # Для угла квартала со сторонами e1, e2, биссектриса B делит угол пополам.
        # Чтобы ни одна вершина контура не выходила за стороны угла с отступом setback_m,
        # находим минимальные проекции вдоль биссектрисы и перпендикуляра
        min_proj_b = min(px * bx + py * by for px, py in coords)
        # Полуразмах контура перпендикулярно и вдоль биссектрисы
        half_span = max(math.hypot(px, py) for px, py in coords)
        
        # Угол между стороной и биссектрисой: angle_deg / 2
        half_angle_rad = math.radians(corner.get("angle_deg", 90.0) / 2.0)
        sin_half = math.sin(half_angle_rad)
        if sin_half < 0.1:
            sin_half = 0.7071

        # Расстояние от вершины угла до центра секции вдоль биссектрисы
        dist = (setback_m + half_span) / sin_half
    else:
        half_span = math.hypot(section_type.width / 2.0, section_type.depth / 2.0)
        dist = setback_m + half_span * 1.5

    cx = vx + bx * dist
    cy = vy + by * dist

    sec = PlacedSection(
        section_type=section_type,
        x=round(cx, 4),
        y=round(cy, 4),
        angle=round(angle, 2),
        floors=floors,
    )
    return Building(sections=[sec], typology="CORNER")
