"""Пакет городской морфологии и объемно-пространственной композиции застройки."""

from src.morphology.street_wall import (
    StreetEdge,
    extract_street_frontages,
    align_building_to_street,
    orient_courtyard_inward,
    detect_block_corners,
)
from src.morphology.facade_splitter import (
    can_split_building,
    enforce_facade_length_limit,
    apply_facade_staggering,
)
from src.morphology.skyline import (
    find_best_accent_positions,
    apply_skyline_hierarchy,
    enforce_courtyard_dh_ratio,
)

__all__ = [
    "StreetEdge",
    "extract_street_frontages",
    "align_building_to_street",
    "orient_courtyard_inward",
    "detect_block_corners",
    "can_split_building",
    "enforce_facade_length_limit",
    "apply_facade_staggering",
    "find_best_accent_positions",
    "apply_skyline_hierarchy",
    "enforce_courtyard_dh_ratio",
]
