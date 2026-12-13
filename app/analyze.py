"""Анализ ответа ученика: откуда могло взяться его число.

Маленькой модели трудно самой понять, как ученик получил неверный ответ. Сервис подсказывает
ей это заранее, без модели и за миллисекунды:
  * как ответ ученика связан с верным (в 2 раза больше, другой знак, сдвиг запятой, 1000 вместо 1024);
  * какое простое действие с числами из условия даёт ответ ученика (20 / 0,5, 5 · 8, 90 − 65).
Строка с анализом добавляется в промпт; модель обучена превращать её в конкретный диагноз.
Верный ответ этой строкой не раскрывается: в ней только ответ ученика и числа из условия.
"""

from __future__ import annotations

import re
from itertools import permutations

from app.leak import _as_number, is_same_answer, normalize

_NUM_RE = re.compile(r"(?<![\w^])[−\-]?\d+(?:[.,]\d+)?")
_RATIOS = (2, 3, 4, 5, 10, 100, 1000)


def _value(text: str) -> float | None:
    """Число из ответа: «0,4 Вб», «x > 5», «9/12», «−3»."""
    v = _as_number(text)
    if v is not None:
        return float(v)
    t = normalize(text)
    frac = re.search(r"(-?\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", t)
    if frac and float(frac.group(2)) != 0:
        return float(frac.group(1)) / float(frac.group(2))
    m = re.search(r"-?\d+(?:\.\d+)?", t)
    return float(m.group(0)) if m else None


def _task_numbers(task: str, limit: int = 6) -> list[float]:
    out = []
    for m in _NUM_RE.finditer(task):
        v = float(m.group(0).replace("−", "-").replace(",", "."))
        if v not in out:
            out.append(v)
        if len(out) >= limit:
            break
    return out


def _close(a: float, b: float) -> bool:
    # только относительный допуск 0,5 %: абсолютный (0,006) давал ложные «в 100 раз меньше» на малых числах
    return abs(a - b) <= max(1e-9, 0.005 * max(abs(a), abs(b)))


def fmt(x: float, paren: bool = True) -> str:
    s = f"{x:.4f}".rstrip("0").rstrip(".")
    s = "0" if s in ("-0", "") else s
    s = s.replace("-", "−").replace(".", ",")
    return f"({s})" if paren and s.startswith("−") else s


def _expressions(nums: list[float]):
    """(текст, значение, надёжно) от простого к сложному.

    Отбрасываем действия, которые совпадают случайно: умножение и деление на 1, прибавление крошечного
    числа (360 − 0,1), корни, тройки при длинном списке чисел. «Надёжно» — действия, которые на
    случайных числах совпадают редко (проверено на 4370 ответах): a · b, a / b, a · 2, a + b, тройки.
    Разность, «180 − a» и «(a + b) · 2» совпадают случайно чаще: их показываем модели в анализе,
    но не вписываем в эталонные диагнозы для обучения."""
    nums = [a for a in nums if a not in (0, 1)]
    for a, b in permutations(nums, 2):
        if abs(b) >= 0.02 * abs(a) and abs(a) >= 0.02 * abs(b):
            yield f"{fmt(a)} + {fmt(b)}", a + b, True
            yield f"{fmt(a)} − {fmt(b)}", a - b, False
        yield f"{fmt(a)} · {fmt(b)}", a * b, True
        yield f"{fmt(a)} / {fmt(b)}", a / b, True
        yield f"({fmt(a)} + {fmt(b)}) · 2", (a + b) * 2, False
    if len(nums) <= 4:   # сумма трёх чисел условия (сложил измерения вместо умножения)
        for a, b, c in permutations(nums, 3):
            if a < b < c:
                yield f"{fmt(a)} + {fmt(b)} + {fmt(c)}", a + b + c, False
    for a in nums:
        if a != 2:   # 2 · 2 и 2 / 2 — случайные совпадения
            yield from ((f"{fmt(a)} · 2", a * 2, True), (f"{fmt(a)} / 2", a / 2, True),
                        (f"{fmt(a)}²", a * a, True))
        for k in (90, 180, 360):
            if 0 < a < k:
                yield f"{k} − {fmt(a)}", k - a, False
    if len(nums) <= 4:
        for a, b, c in permutations(nums, 3):
            yield f"{fmt(a)} · {fmt(b)} · {fmt(c)}", a * b * c, True
            yield f"{fmt(a)} · {fmt(b)} / {fmt(c)}", a * b / c, True
            yield f"{fmt(a)} / ({fmt(b)} · {fmt(c)})", a / (b * c), True


def relation(student: float, correct: float) -> str | None:
    if correct == 0 or student == 0:
        return None
    if _close(student, -correct):
        return "отличается от верного только знаком"
    r = student / correct
    if _close(student * correct, 1) and not _close(abs(student), 1):
        return "— обратная величина к верному (например, частота вместо периода)"
    for k in _RATIOS:
        if _close(r, k):
            return f"в {k} раз больше верного" if k not in (2, 3, 4) else f"в {k} раза больше верного"
        if _close(r, 1 / k):
            return f"в {k} раз меньше верного" if k not in (2, 3, 4) else f"в {k} раза меньше верного"
    if float(student).is_integer() and float(correct).is_integer() and \
            (_close(r, 1000 / 1024) or _close(r, 1024 / 1000)):
        return "похоже, взято 1000 вместо 1024 (или наоборот)"
    if _close(abs(student), abs(correct)) is False and float(student).is_integer() and float(correct).is_integer() \
            and abs(student - correct) <= 2:
        return f"отличается от верного на {fmt(abs(student - correct))}"
    return None


def student_expression(row: dict, reliable_only: bool = False) -> str:
    """Простое действие с числами условия, которое даёт неверный ответ ученика («20 / 0,5»), или ""."""
    if is_same_answer(row.get("student_answer", ""), row.get("correct_answer", "")):
        return ""
    s, c = _value(row.get("student_answer", "")), _value(row.get("correct_answer", ""))
    if s is None:
        return ""
    for text, val, reliable in _expressions(_task_numbers(row.get("task", ""))):
        if c is not None and _close(val, c):
            continue
        if _close(val, s):
            return text if reliable or not reliable_only else ""
    return ""


def grounded_diagnosis(row: dict, diagnosis: str) -> str:
    """Для обучения: эталонный диагноз с привязкой к числу ученика.
    «Твой ответ 40 — это 20 / 0,5. Ты разделил…» — так модель учится называть ошибку конкретно,
    по строке анализа, а не повторять заученную фразу темы. Верный ответ здесь не раскрывается."""
    expr = student_expression(row, reliable_only=True)
    if not expr or diagnosis.lower().startswith(("верно", "дұрыс")):
        return diagnosis
    ans = row["student_answer"].strip()
    if row.get("language") == "kk":
        return f"Сенің жауабың {ans} — бұл {expr}. {diagnosis}"
    return f"Твой ответ {ans} — это {expr}. {diagnosis}"


def analyze(row: dict) -> str:
    """Строка анализа для промпта или пустая строка, если ответ верный или ничего не найдено."""
    if is_same_answer(row.get("student_answer", ""), row.get("correct_answer", "")):
        return ""
    s, c = _value(row.get("student_answer", "")), _value(row.get("correct_answer", ""))
    if s is None:
        return ""
    parts = []
    if c is not None:
        rel = relation(s, c)
        if rel:
            parts.append(rel if rel.startswith("похоже") else f"ответ ученика {rel}")
    expr = student_expression(row)
    if expr:
        parts.append(f"ответ ученика получается как {expr}")
    return "; ".join(parts)
