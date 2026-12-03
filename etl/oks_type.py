# -*- coding: utf-8 -*-
"""Определение вида ОКС: Н (нелинейный), П (промышленный), Л (линейный).

Вход — название проекта + заголовки документов. Без LLM, по ключевым словам.
"""
from __future__ import annotations

import re
from typing import Iterable

# (ключевое слово, вес)
_LINEAR = [
    ("линейн", 3), ("автодорог", 3), ("дорог", 2), ("трубопровод", 3),
    ("газопровод", 3), ("нефтепровод", 3), ("водопровод", 2), ("канализац", 1),
    ("лэп", 3), ("линия электропередач", 3), ("кабельн", 1), ("мост", 2),
    ("путепровод", 2), ("тоннель", 3), ("железнодорож", 3), ("трамвай", 2),
    ("метрополитен", 3), ("удс", 2), ("улично дорож", 2), ("трасса", 2),
]
_INDUSTRIAL = [
    ("завод", 3), ("фабрик", 3), ("производств", 2), ("промышленн", 2),
    ("цех", 3), ("комбинат", 3), ("очистн", 3), ("сооружен", 1), ("тэц", 3),
    ("грэс", 3), ("котельн", 2), ("полигон", 2), ("переработк", 2),
    ("выпуск продукции", 2), ("терминал", 2), ("элеватор", 2), ("карьер", 2),
]
_NONLINEAR = [
    ("жилой", 3), ("жк", 2), ("квартир", 2), ("жилое", 2), ("дом", 1),
    ("здани", 1), ("школ", 3), ("детск", 2), ("доо", 3), ("доу", 3),
    ("дошкольн", 3), ("образовательн", 2), ("больниц", 3), ("поликлиник", 3),
    ("офис", 2), ("торгов", 2), ("спорт", 2), ("бассейн", 2), ("гостиниц", 2),
    ("общественн", 1), ("административн", 1), ("нежилое здание", 2),
]


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^0-9a-zа-я]+", " ", (s or "").lower().replace("ё", "е")).split())


def _score(text: str, table: list[tuple[str, int]]) -> int:
    return sum(w for kw, w in table if kw in text)


def detect_oks_kind(name: str, doc_titles: Iterable[str] = ()) -> dict:
    """Вернуть {kind: 'Н'|'П'|'Л', confidence, scores, evidence}."""
    text = _norm(name + " " + " ".join(doc_titles))
    scores = {
        "Л": _score(text, _LINEAR),
        "П": _score(text, _INDUSTRIAL),
        "Н": _score(text, _NONLINEAR),
    }
    kind = max(scores, key=lambda k: (scores[k], k == "Н"))
    ordered = sorted(scores.values(), reverse=True)
    margin = ordered[0] - ordered[1]
    confidence = "high" if scores[kind] >= 3 and margin >= 2 else "medium" if scores[kind] >= 2 and margin >= 1 else "low"
    evidence = [kw for kw, _ in (_LINEAR if kind == "Л" else _INDUSTRIAL if kind == "П" else _NONLINEAR) if kw in text][:5]
    return {"kind": kind, "confidence": confidence, "scores": scores, "evidence": evidence}


def to_schema_oks_type(kind: str) -> str:
    """Значение для projects.oks_type (check: linear/nonlinear/unknown)."""
    return "linear" if kind == "Л" else "nonlinear" if kind in ("Н", "П") else "unknown"


if __name__ == "__main__":
    cases = [
        ("Жилой комплекс с подземной автостоянкой", [], "Н"),
        ("Завод по выпуску продукции из пластика", [], "П"),
        ("Реконструкция нежилого здания очистных сооружений", [], "П"),
        ("Строительство автомобильной дороги", [], "Л"),
        ("Прочее", ["Дошкольное образовательное учреждение на 200 мест"], "Н"),
    ]
    for name, docs, want in cases:
        got = detect_oks_kind(name, docs)["kind"]
        print(f"{got} (want {want}) :: {name[:60]}")
        assert got == want, (name, got, want)
    print("oks_type self-check OK")
