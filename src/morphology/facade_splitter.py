"""Модуль ограничения длины фасадов и пешеходной проницаемости (Facade Porosity & Splitter).

Реализует требования Стандарта ДОМ.РФ и СП 42.13330:
1. Ограничение длины непрерывного фасада (<= 80 м для среднеэтажной модели).
2. Формирование сквозных пешеходных разрывов (>= 12 м) между корпусами.
3. Пластика фасадов: сбивка осей (Staggering) на 1.5-2.0 м для устранения монотонности застройки.
"""

from __future__ import annotations

import math
from typing import Sequence

from shapely.affinity import rotate
from shapely.geometry import Polygon
from src.models.building import Building, PlacedSection


def get_max_continuous_facade_length(building: Building) -> float:
    """Вычислить максимальную длину непрерывного фронта (фасада) здания.

    Для линейных зданий (LINEAR) — протяженность цепочки секций по фронту.
    Для угловых (L_SHAPE) и П-образных (U_SHAPE) корпусов — максимальная протяженность
    отдельного крыла/фасада в локальной системе координат корпуса.
    """
    if not building.sections:
        return 0.0
    if len(building.sections) == 1:
        return float(building.sections[0].section_type.width)

    typology = getattr(building, "typology", "LINEAR").upper()

    # Если все секции соосны, фронт равен сумме ширин секций
    angles = [round(s.angle % 180.0, 1) for s in building.sections]
    is_collinear = len(set(angles)) <= 1

    if typology == "LINEAR" or is_collinear:
        return float(sum(s.section_type.width for s in building.sections))

    # Для угловых, П-образных и замкнутых дворовых корпусов:
    # Габариты отдельных крыльев определяются в локальной системе координат первого фасада
    try:
        fp = building.footprint
        if fp.is_empty:
            return float(sum(s.section_type.width for s in building.sections))

        ang = building.sections[0].angle
        rot_fp = rotate(fp, -ang, origin=(0, 0), use_radians=False) if ang != 0.0 else fp
        min_x, min_y, max_x, max_y = rot_fp.bounds
        span_x = max_x - min_x
        span_y = max_y - min_y
        return max(float(span_x), float(span_y))
    except Exception:
        return float(sum(s.section_type.width for s in building.sections))


def can_split_building(building: Building, max_length_m: float = 80.0) -> bool:
    """Проверить, превышает ли здание нормативный лимит длины сплошного фасада (> max_length_m).

    Строгое соответствие Стандарту ДОМ.РФ: если непрерывный фронт строго превышает
    max_length_m (80 м для среднеэтажной модели), требуется деление на независимые объемы.
    """
    if len(building.sections) <= 1:
        return False
    max_len = get_max_continuous_facade_length(building)
    return max_len > max_length_m


def _determine_chunk_typology(
    chunk: Sequence[PlacedSection],
    parent_typology: str,
) -> str:
    """Определить типологию блока секций после разрезания."""
    parent_typ = parent_typology.upper()
    if parent_typ == "LINEAR":
        return "LINEAR"

    # Если в блоке нет угловых секций и секции соосны, это линейный фронт
    has_corner = any(getattr(s.section_type, "category", "").upper() == "CORNER" for s in chunk)
    if not has_corner:
        angles = {round(s.angle % 180.0, 1) for s in chunk}
        if len(angles) <= 1:
            return "LINEAR"

    return parent_typ


def _split_complex_building(
    building: Building,
    max_length_m: float = 80.0,
    gap_m: float = 12.0,
) -> list[Building]:
    """Разрезать угловой или П-образный корпус при превышении лимита длины отдельного крыла."""
    sections = building.sections
    typology = getattr(building, "typology", "LINEAR").upper()

    corners = [s for s in sections if getattr(s.section_type, "category", "").upper() == "CORNER"]
    if not corners:
        return _split_linear_building(building, max_length_m=max_length_m, gap_m=gap_m)

    # Для L-образного корпуса с одним углом
    if typology == "L_SHAPE" or len(corners) == 1:
        corner = corners[0]
        # Разделяем секции на соосные углу (крыло 1) и перпендикулярные углу (крыло 2)
        wing1: list[PlacedSection] = []
        wing2: list[PlacedSection] = []
        c_ang = round(corner.angle % 180.0, 1)

        for s in sections:
            if s is corner:
                continue
            s_ang = round(s.angle % 180.0, 1)
            if s_ang == c_ang:
                wing1.append(s)
            else:
                wing2.append(s)

        # Длина крыльев
        len1 = corner.section_type.width + sum(s.section_type.width for s in wing1)
        len2 = (corner.section_type.depth_small or corner.section_type.depth) + sum(s.section_type.width for s in wing2)

        # Выбираем крыло, превышающее лимит
        target_wing = wing1 if len1 >= len2 else wing2
        other_wing = wing2 if len1 >= len2 else wing1
        corner_dim = corner.section_type.width if len1 >= len2 else (corner.section_type.depth_small or corner.section_type.depth)

        # Сортируем секции целевого крыла по удаленности от угла
        target_wing.sort(key=lambda s: math.hypot(s.x - corner.x, s.y - corner.y))

        # Сколько секций умещается в Chunk 0 вместе с углом
        current_len = corner_dim
        chunk0_target: list[PlacedSection] = []
        chunk1_target: list[PlacedSection] = []

        for s in target_wing:
            w = s.section_type.width
            if current_len + w <= max_length_m:
                chunk0_target.append(s)
                current_len += w
            else:
                chunk1_target.append(s)

        if not chunk1_target:
            return [building]

        # Chunk 0 сохраняет угол, второе крыло и начальную часть длинного крыла
        chunk0_sections = [corner] + other_wing + chunk0_target
        # Chunk 1 получает отрезанные удаленные секции длинного крыла
        chunk1_sections = chunk1_target

        # Вектор сдвига от угла вдоль длинного крыла к Chunk 1
        ref_s = chunk0_target[-1] if chunk0_target else corner
        dx = chunk1_sections[0].x - ref_s.x
        dy = chunk1_sections[0].y - ref_s.y
        dist = math.hypot(dx, dy)
        ux = dx / dist if dist > 1e-4 else math.cos(math.radians(chunk1_sections[0].angle))
        uy = dy / dist if dist > 1e-4 else math.sin(math.radians(chunk1_sections[0].angle))

        # Chunk 0 остается строго на месте
        b0 = Building(sections=chunk0_sections, typology="L_SHAPE")

        # Chunk 1 сдвигается вперед на gap_m
        shifted_c1 = [
            PlacedSection(
                section_type=s.section_type,
                x=round(s.x + ux * gap_m, 4),
                y=round(s.y + uy * gap_m, 4),
                angle=s.angle,
                floors=s.floors,
                is_flipped=s.is_flipped,
                floor_height=s.floor_height,
                ground_floor_height=s.ground_floor_height,
            )
            for s in chunk1_sections
        ]
        b1 = Building(sections=shifted_c1, typology="LINEAR")
        return [b0, b1]

    # Для U-образного корпуса с двумя углами
    if typology == "U_SHAPE" or len(corners) >= 2:
        c_left, c_right = corners[0], corners[1]
        # Проверяем задний фасад между углами
        back_secs = [
            s for s in sections
            if s not in (c_left, c_right) and round(s.angle % 180.0, 1) == round(c_left.angle % 180.0, 1)
        ]
        back_secs.sort(key=lambda s: math.hypot(s.x - c_left.x, s.y - c_left.y))
        back_len = c_left.section_type.width + sum(s.section_type.width for s in back_secs) + c_right.section_type.width

        if back_len > max_length_m and back_secs:
            mid_idx = max(1, len(back_secs) // 2)
            left_back = back_secs[:mid_idx]
            right_back = back_secs[mid_idx:]

            left_wings = [s for s in sections if s not in (c_left, c_right) and s not in back_secs and math.hypot(s.x - c_left.x, s.y - c_left.y) < math.hypot(s.x - c_right.x, s.y - c_right.y)]
            right_wings = [s for s in sections if s not in (c_left, c_right) and s not in back_secs and s not in left_wings]

            chunk0_secs = [c_left] + left_wings + left_back
            chunk1_secs = right_back + [c_right] + right_wings

            dx = c_right.x - c_left.x
            dy = c_right.y - c_left.y
            dist = math.hypot(dx, dy)
            ux = dx / dist if dist > 1e-4 else math.cos(math.radians(c_left.angle))
            uy = dy / dist if dist > 1e-4 else math.sin(math.radians(c_left.angle))

            b0 = Building(sections=chunk0_secs, typology="L_SHAPE")
            shifted_c1 = [
                PlacedSection(
                    section_type=s.section_type,
                    x=round(s.x + ux * gap_m, 4),
                    y=round(s.y + uy * gap_m, 4),
                    angle=s.angle,
                    floors=s.floors,
                    is_flipped=s.is_flipped,
                    floor_height=s.floor_height,
                    ground_floor_height=s.ground_floor_height,
                )
                for s in chunk1_secs
            ]
            b1 = Building(sections=shifted_c1, typology="L_SHAPE")
            res_chunks: list[Building] = []
            for b_chunk in (b0, b1):
                if can_split_building(b_chunk, max_length_m):
                    res_chunks.extend(_split_complex_building(b_chunk, max_length_m=max_length_m, gap_m=gap_m))
                else:
                    res_chunks.append(b_chunk)
            return res_chunks

    # Универсальный fallback на линейное разбиение
    return _split_linear_building(building, max_length_m=max_length_m, gap_m=gap_m)


def _split_linear_building(
    building: Building,
    max_length_m: float = 80.0,
    gap_m: float = 12.0,
) -> list[Building]:
    """Разбить линейное здание на блоки <= max_length_m с пешеходным разрывом >= gap_m."""
    sections = building.sections
    chunks: list[list[PlacedSection]] = []
    current_chunk: list[PlacedSection] = []
    current_len = 0.0

    for s in sections:
        w = s.section_type.width
        if current_chunk and (current_len + w > max_length_m):
            chunks.append(current_chunk)
            current_chunk = [s]
            current_len = w
        else:
            current_chunk.append(s)
            current_len += w

    if current_chunk:
        chunks.append(current_chunk)

    if len(chunks) <= 1:
        return [building]

    # 2. Вычисляем вектор оси застройки (направление от Chunk 0 к Chunk 1)
    c0_x = sum(s.x for s in chunks[0]) / len(chunks[0])
    c0_y = sum(s.y for s in chunks[0]) / len(chunks[0])
    c1_x = sum(s.x for s in chunks[1]) / len(chunks[1])
    c1_y = sum(s.y for s in chunks[1]) / len(chunks[1])
    dx = c1_x - c0_x
    dy = c1_y - c0_y
    dist = math.hypot(dx, dy)
    if dist > 1e-4:
        ux, uy = dx / dist, dy / dist
    else:
        ang_rad = math.radians(sections[0].angle)
        ux, uy = math.cos(ang_rad), math.sin(ang_rad)

    # 3. Раздвигаем блоки вдоль оси застройки для формирования нормативного разрыва (>= 12 м).
    # Chunk 0 остается строго на своей исходной позиции (shift = 0).
    # Chunk 1 сдвигается на gap_m, Chunk 2 — на 2 * gap_m и т.д.
    split_buildings: list[Building] = []

    for chunk_idx, chunk in enumerate(chunks):
        shift_amount = chunk_idx * gap_m
        shift_x = ux * shift_amount
        shift_y = uy * shift_amount

        shifted_sections: list[PlacedSection] = []
        for s in chunk:
            shifted_sections.append(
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

        chunk_typology = _determine_chunk_typology(chunk, getattr(building, "typology", "LINEAR"))
        split_buildings.append(Building(sections=shifted_sections, typology=chunk_typology))

    return split_buildings


def enforce_facade_length_limit(
    building: Building,
    max_length_m: float = 80.0,
    gap_m: float = 12.0,
) -> list[Building]:
    """Разделить протяженный корпус (> 80 м) на независимые объемы с пешеходным разрывом.

    Реализует требования Стандарта ДОМ.РФ и СП 42.13330:
    1. Строгое деление непрерывного фронта > 80 м на корпусы <= 80 м с пешеходным разрывом >= 12 м.
    2. Сохранение стартовой позиции Chunk 0 на своем месте; Chunk 1, Chunk 2 сдвигаются вперед по вектору оси.
    3. Корректная обработка корпусов разной типологии (LINEAR, U_SHAPE, L_SHAPE).

    Args:
        building: Исходное протяженное здание.
        max_length_m: Предельная длина непрерывного фронта по Стандарту ДОМ.РФ (по умолчанию 80 м).
        gap_m: Нормативная ширина пешеходного разрыва (по умолчанию 12 м).

    Returns:
        Список разделенных зданий с нормативными габаритами.
    """
    if not can_split_building(building, max_length_m):
        return [building]

    typology = getattr(building, "typology", "LINEAR").upper()
    if typology in ("U_SHAPE", "L_SHAPE", "COURTYARD"):
        try:
            return _split_complex_building(building, max_length_m=max_length_m, gap_m=gap_m)
        except Exception:
            return _split_linear_building(building, max_length_m=max_length_m, gap_m=gap_m)

    return _split_linear_building(building, max_length_m=max_length_m, gap_m=gap_m)


def apply_facade_staggering(
    building: Building,
    offset_m: float = 2.0,
    alternate_every: int = 1,
) -> Building:
    """Применить сбивку осей секций (Staggering) для создания архитектурного ритма и пластики фасада.

    Смещает секции по нормали (перпендикуляру) к фасаду каждой секции на 1.5–2.0 м.
    Угловые секции (CORNER) остаются зафиксированными на месте, чтобы сохранять геометрию угла.
    Полностью сохраняет ориентацию, этажность, высоты этажей и параметры секций.

    Args:
        building: Исходное здание.
        offset_m: Величина смещения в метрах (по умолчанию 2.0 м, норматив ДОМ.РФ 1.5-2.0 м).
        alternate_every: Шаг чередования секций (по умолчанию 1: четные на месте, нечетные со сдвигом).

    Returns:
        Новый объект Building со сбитыми осями секций.
    """
    if len(building.sections) <= 2:
        return building

    new_sections: list[PlacedSection] = []
    for idx, s in enumerate(building.sections):
        # Угловые секции не смещаем, чтобы не разрывать стык крыльев
        is_corner = getattr(s.section_type, "category", "").upper() == "CORNER"

        # Чередуем смещение: секции 0, 2, ... на исходной оси, секции 1, 3, ... со сдвигом (ризалиты)
        step_factor = 1.0 if ((idx // alternate_every) % 2 == 1 and not is_corner) else 0.0

        # Нормаль (перпендикуляр) к фасаду конкретной секции
        ang_rad = math.radians(s.angle)
        nx, ny = -math.sin(ang_rad), math.cos(ang_rad)

        shift_x = nx * (offset_m * step_factor)
        shift_y = ny * (offset_m * step_factor)

        new_sections.append(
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

    return Building(sections=new_sections, typology=getattr(building, "typology", "LINEAR"))
