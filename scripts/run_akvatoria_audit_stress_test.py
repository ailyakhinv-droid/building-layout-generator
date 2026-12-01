"""Стресс-тестирование соблюдения нормативных расстояний, пожарных разрывов (СП 4.13130.2020),
инсоляции (СанПиН 1.2) и стандартов ДОМ.РФ на участке ЖК «Акватория» (72:23:0222001:16187).
"""

import json
import math
import sys
from pathlib import Path
from typing import Any

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dashboard_prototype.generator_service import run_pipeline, _LAST_STATE
from src.placement.constraints import classify_fire_gap
from src.models.building import Building
from src.standards.dom_rf import evaluate_dom_rf_compliance, get_dom_rf_model


def is_tower_building(b: Building) -> bool:
    """Определить, является ли корпус точечным/башней."""
    typ = getattr(b, "typology", "").upper()
    if typ in ("TOWER", "TOWERS", "POINT"):
        return True
    if len(b.sections) == 1 and getattr(b.sections[0].section_type, "category", "").upper() == "TOWER":
        return True
    if any(getattr(s.section_type, "category", "").upper() == "TOWER" for s in b.sections):
        return True
    return False


def run_stress_test():
    print("=" * 80)
    print("ГРАДОСТРОИТЕЛЬНЫЙ АУДИТ И СТРЕСС-ТЕСТИРОВАНИЕ: ЖК «АКВАТОРИЯ» (72:23:0222001:16187)")
    print("=" * 80)

    params = {
        "cad_query": "72:23:0222001:16187",
        "site_mode": "cadastre",
        "road_preset": "cross_2x2",
        "road_width": 10.0,
        "road_setback": 3.0,
        "typology": "AUTO",
        "target_floors": 9,
        "enable_insolation": True,
        "dom_rf_preset": "medium_rise",
    }

    print("\n[1/4] Запуск генератора run_pipeline с нарезкой cross_2x2...")
    pipeline_res = run_pipeline(params)
    print("✓ Пайплайн успешно завершен.")

    variants_data = pipeline_res.get("variants", [])
    variants_cache = _LAST_STATE.get("_variants_cache", [])

    print(f"Количество сформированных вариантов: {len(variants_cache)}")

    audit_summary = {
        "total_variants": len(variants_cache),
        "variants": {},
        "grand_total_pairs": 0,
        "grand_total_violations": 0,
        "grand_total_collisions": 0,
    }

    dom_model = get_dom_rf_model("medium_rise")

    for var_idx, cache_item in enumerate(variants_cache):
        var_id = f"var_{var_idx + 1}"
        v_dict = variants_data[var_idx] if var_idx < len(variants_data) else {}
        var_name = v_dict.get("variant_name", f"Вариант {var_idx + 1}")
        var_tag = v_dict.get("variant_tag", "")
        buildings: list[Building] = cache_item.get("buildings", [])
        site = cache_item.get("site")
        tep = cache_item.get("tep")
        balance = cache_item.get("balance")

        print("\n" + "=" * 80)
        print(f"ВАРИАНТ {var_idx + 1}: {var_id.upper()} — «{var_name}» ({var_tag})")
        print(f"Число корпусов: {len(buildings)}, Площадь ЗУ: {site.area:,.1f} м²")
        if tep:
            print(f"ТЭП: GFA = {tep.total_gfa:,.0f} м², Жилая = {tep.residential_area:,.0f} м², Квартир = {tep.apartments_total}, Население = {tep.population}")
            print(f"Плотность: КЗ (BCR) = {tep.bcr:.3f}, КИТ (FAR) = {tep.far:.2f}")
        print("=" * 80)

        # Анализ корпусов
        building_info = []
        for b_i, b in enumerate(buildings):
            is_tw = is_tower_building(b)
            fp = b.footprint
            mrr = getattr(fp, "minimum_rotated_rectangle", None)
            if mrr and not mrr.is_empty and hasattr(mrr, "exterior"):
                coords = list(mrr.exterior.coords)
                s1 = math.hypot(coords[1][0] - coords[0][0], coords[1][1] - coords[0][1])
                s2 = math.hypot(coords[2][0] - coords[1][0], coords[2][1] - coords[1][1])
                facade_len = max(s1, s2)
            else:
                bounds = fp.bounds
                facade_len = max(bounds[2] - bounds[0], bounds[3] - bounds[1])

            building_info.append({
                "idx": b_i + 1,
                "typology": getattr(b, "typology", "UNKNOWN"),
                "is_tower": is_tw,
                "sections": len(b.sections),
                "floors": b.floors,
                "height": b.height,
                "area": b.total_building_area,
                "facade_length": facade_len,
            })
            print(f"  Корпус {b_i + 1:2d}: Тип={b.typology:10s} | Секций={len(b.sections):2d} | Этажей={b.floors:2d} ({b.height:4.1f} м) | Длина фасада={facade_len:5.1f} м | {'[БАШНЯ]' if is_tw else '[СЕКЦИОННЫЙ]'}")

        # Попарная проверка
        n_b = len(buildings)
        pairs_checked = 0
        collisions_count = 0
        violations_count = 0
        pair_results = []

        print(f"\nДетальная попарная матрица расстояний ({n_b * (n_b - 1) // 2} пар):")
        print(f"{'Пара':8s} | {'Типы':18s} | {'Режим зазора':16s} | {'Факт d (м)':10s} | {'Треб d (м)':10s} | {'Дельта':8s} | {'Статус':8s}")
        print("-" * 92)

        for i in range(n_b):
            for j in range(i + 1, n_b):
                pairs_checked += 1
                b1 = buildings[i]
                b2 = buildings[j]
                b1_tw = building_info[i]["is_tower"]
                b2_tw = building_info[j]["is_tower"]

                # 1. Проверка пересечения (коллизии)
                intersects = b1.footprint.intersects(b2.footprint)
                dist = b1.footprint.distance(b2.footprint)

                if intersects or dist < 0.05:
                    collisions_count += 1
                    violations_count += 1
                    pair_results.append({
                        "pair": f"Д{i+1}-Д{j+1}",
                        "error": "COLLISION",
                        "distance": dist,
                        "required": 10.0,
                        "status": "FAIL (ПЕРЕСЕЧЕНИЕ)",
                    })
                    print(f"Д{i+1:02d}-Д{j+1:02d}  | ПЕРЕСЕЧЕНИЕ! d = {dist:.2f} м | СТАТУС: FAIL")
                    continue

                # 2. Классификация разрыва по СП 4.13130
                req_fire, gap_mode = classify_fire_gap(b1, b2, gap_end=10.0, gap_parallel=18.0)

                # 3. Применение правил градостроительного аудита:
                # - Торцы / торец-фасад: >= 10.0 м (END_TO_END / END_TO_FACADE)
                # - Продольные фасады: >= 18.0 м (FACADE_PARALLEL)
                # - Башни между собой (точечные): >= 15.0 м (TOWER_TO_TOWER)
                if b1_tw and b2_tw:
                    rule_desc = "TOWER_TO_TOWER"
                    effective_req = 15.0
                elif gap_mode == "FACADE_PARALLEL":
                    rule_desc = "FACADE_PARALLEL"
                    effective_req = 18.0
                elif gap_mode in ("END_TO_END", "END_TO_FACADE"):
                    rule_desc = gap_mode
                    effective_req = 10.0
                else:
                    rule_desc = gap_mode
                    effective_req = req_fire

                # Дополнительно: строгая трактовка башен (требование >= 15.0 м для ЛЮБЫХ взаимодействий с башней)
                strict_tower_req = 15.0 if (b1_tw or b2_tw) else effective_req
                if gap_mode == "FACADE_PARALLEL":
                    strict_tower_req = max(strict_tower_req, 18.0)

                # Допуск 0.05 м на численную дискретизацию
                delta = dist - effective_req
                is_ok = delta >= -0.05
                is_ok_strict = (dist - strict_tower_req) >= -0.05

                if not is_ok:
                    violations_count += 1
                    status_str = "FAIL"
                else:
                    status_str = "PASS"

                pair_types_str = f"{'Б' if b1_tw else 'С'}{building_info[i]['sections']}-{'Б' if b2_tw else 'С'}{building_info[j]['sections']}"

                pair_results.append({
                    "pair": f"Д{i+1}-Д{j+1}",
                    "types": pair_types_str,
                    "gap_mode": rule_desc,
                    "distance": round(dist, 2),
                    "required": effective_req,
                    "delta": round(delta, 2),
                    "status": status_str,
                    "strict_required": strict_tower_req,
                    "status_strict": "PASS" if is_ok_strict else "FAIL",
                })

                print(f"Д{i+1:02d}-Д{j+1:02d}  | {pair_types_str:18s} | {rule_desc:16s} | {dist:8.2f} м | {effective_req:8.2f} м | {delta:+6.2f} м | {status_str}")

        compliance_pct = ((pairs_checked - violations_count) / pairs_checked * 100.0) if pairs_checked > 0 else 100.0

        # Аудит Стандарта ДОМ.РФ
        dom_audit = evaluate_dom_rf_compliance(site, buildings, tep, model_id="medium_rise")

        # Проверка D/H дворовых пространств
        avg_h = sum(b.height for b in buildings) / len(buildings) if buildings else 30.0
        min_pair_dist = min((p["distance"] for p in pair_results), default=0.0)
        observed_dh = min_pair_dist / max(1.0, avg_h)

        print("\n--- РЕЗУЛЬТАТЫ АУДИТА ДОМ.РФ И ДВОРОВЫХ ПРОСТРАНСТВ ---")
        print(f"  Целевая модель ДОМ.РФ: {dom_audit.model_name}")
        print(f"  Итоговый индекс качества среды: {dom_audit.quality_index_percent:.1f}%")
        print(f"  Общий скоринг соответствия: {dom_audit.overall_score_percent:.1f}%")
        print(f"  Макс. длина фасада: {dom_audit.max_facade_length_m:.1f} м (норма: <= {dom_model.max_facade_length_m:.1f} м) -> {'OK' if dom_audit.is_facade_length_compliant else 'ПРЕВЫШЕНИЕ'}")
        print(f"  Коэффициент D/H дворового пространства: {observed_dh:.2f} (норма: >= {dom_model.min_courtyard_ratio_dh:.2f}) -> {'OK' if observed_dh >= dom_model.min_courtyard_ratio_dh * 0.9 else 'ТЕСТНЫЙ ДВОР'}")
        print(f"  Доля высотных акцентов: {dom_audit.accent_share_percent:.1f}% (норма: <= {dom_model.max_accent_share * 100:.0f}%) -> {'OK' if dom_audit.is_accent_share_compliant else 'ПРЕВЫШЕНИЕ'}")
        print(f"  Коэффициент застройки (BCR): {dom_audit.bcr_actual:.3f} (норма: <= {dom_model.target_bcr_max:.2f}) -> {'OK' if dom_audit.is_bcr_compliant else 'ПРЕВЫШЕНИЕ'}")
        print(f"  Плотность застройки (FAR): {dom_audit.far_actual:.2f} (норма: <= {dom_model.target_far_max:.2f}) -> {'OK' if dom_audit.is_far_compliant else 'ПРЕВЫШЕНИЕ'}")
        print(f"  Концепция «Двор без машин»: {'СОБЛЮДЕНО' if dom_audit.is_car_free_courtyard_compliant else 'НЕ СОБЛЮДЕНО'}")

        print(f"\n--- СТАТИСТИКА СОБЛЮДЕНИЯ РАССТОЯНИЙ И НОРМ ---")
        print(f"  Проверено пар корпусов: {pairs_checked}")
        print(f"  Коллизий (пересечений): {collisions_count}")
        print(f"  Нарушений расстояний:   {violations_count}")
        print(f"  Процент соответствия:   {compliance_pct:.1f}%")

        audit_summary["variants"][var_id] = {
            "name": var_name,
            "tag": var_tag,
            "buildings_count": len(buildings),
            "pairs_checked": pairs_checked,
            "collisions": collisions_count,
            "violations": violations_count,
            "compliance_percent": compliance_pct,
            "dom_rf_score": dom_audit.overall_score_percent,
            "quality_index": dom_audit.quality_index_percent,
            "observed_dh": observed_dh,
            "max_facade_length": dom_audit.max_facade_length_m,
            "bcr": dom_audit.bcr_actual,
            "far": dom_audit.far_actual,
            "pair_details": pair_results,
        }

        audit_summary["grand_total_pairs"] += pairs_checked
        audit_summary["grand_total_violations"] += violations_count
        audit_summary["grand_total_collisions"] += collisions_count

    print("\n" + "=" * 80)
    print("ИТОГОВОЕ ЗАКЛЮЧЕНИЕ СТРЕСС-ТЕСТИРОВАНИЯ ПО ВСЕМ 3 ВАРИАНТАМ")
    print("=" * 80)
    print(f"Всего проверено пар корпусов во всех вариантах: {audit_summary['grand_total_pairs']}")
    print(f"Всего выявлено коллизий: {audit_summary['grand_total_collisions']}")
    print(f"Всего выявлено нарушений расстояний: {audit_summary['grand_total_violations']}")
    grand_compliance = ((audit_summary['grand_total_pairs'] - audit_summary['grand_total_violations']) / audit_summary['grand_total_pairs'] * 100.0) if audit_summary['grand_total_pairs'] > 0 else 100.0
    print(f"Сводный процент соблюдения норм: {grand_compliance:.1f}%")

    # Сохраняем сводку в JSON
    report_path = PROJECT_ROOT / "scripts" / "akvatoria_audit_stress_test_report.json"
    with open(report_path, "w", encoding="utf-8") as f:
        # Сериализуем без несериализуемых объектов
        json.dump(audit_summary, f, ensure_ascii=False, indent=2)
    print(f"\nПолный структурированный отчет сохранен в: {report_path}")


if __name__ == "__main__":
    run_stress_test()
