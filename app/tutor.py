"""ИИ-репетитор: промпт -> модель -> JSON-ответ.

Бэкенды (переменная окружения TUTOR_BACKEND):
  rule      — шаблонный ответ без модели; базовая линия и проверка, что всё работает.
  hf        — transformers (локально, для отладки). Модель: MODEL_ID (имя на HF или локальная папка).
  llamacpp  — llama-server (OpenAI-совместимый API) по адресу LLAMA_URL; так работает Docker-образ.

Это КАРКАС с базовой моделью без дообучения. Дообучение, сборку GGUF, промпт и постобработку
команды делают сами в рамках правил ТЗ.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.analyze import analyze
from app.leak import is_same_answer, leaks_answer

ROOT = Path(__file__).resolve().parent.parent
SYSTEM_PROMPT = (ROOT / "prompts" / "system.txt").read_text(encoding="utf-8")
DEFAULT_MODEL_ID = "Qwen/Qwen3.5-0.8B"


@dataclass
class TutorAnswer:
    diagnosis: str
    hint_steps: list[str] = field(default_factory=list)
    check_question: str = ""

    def to_dict(self) -> dict:
        return {"diagnosis": self.diagnosis, "hint_steps": self.hint_steps,
                "check_question": self.check_question}

    def text(self) -> str:
        return " ".join([self.diagnosis, *self.hint_steps, self.check_question])


# ---------------------------------------------------------------- промпт

def load_fewshot(path: Path | None = None, k: int = 2) -> list[dict]:
    """Берёт k примеров с эталонными ответами из открытого CSV для few-shot."""
    path = path or ROOT / "data" / "train.csv"
    if k <= 0 or not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("ref_diagnosis") and row.get("is_correct", "false") == "false":
                rows.append(row)
    # по одному примеру на язык, чтобы модель видела оба
    picked, seen = [], set()
    for row in rows:
        if row["language"] not in seen:
            picked.append(row)
            seen.add(row["language"])
        if len(picked) >= k:
            break
    return picked


# ANALYZE=1: в промпт добавляется строка «Анализ ответа ученика» (app/analyze.py)
USE_ANALYZE = os.getenv("ANALYZE", "0") == "1"


def user_message(row: dict, use_analyze: bool | None = None) -> str:
    text = (
        f"Язык: {row['language']}\nПредмет: {row['subject']}\n"
        f"Задача: {row['task']}\nВерный ответ: {row['correct_answer']}\n"
        f"Ответ ученика: {row['student_answer']}"
    )
    if USE_ANALYZE if use_analyze is None else use_analyze:
        note = analyze(row)
        if note:
            text += f"\nАнализ ответа ученика: {note}"
    return text


def split_hints(text: str) -> list[str]:
    """Подсказки в CSV разделены « | ». Делим только по разделителю с пробелами вокруг:
    в формулах модуля (|z|, |ΔH|) тот же символ стоит без пробелов, их резать нельзя."""
    return [s.strip() for s in text.split(" | ") if s.strip()]


def reference_json(row: dict) -> str:
    return json.dumps({
        "diagnosis": row["ref_diagnosis"],
        "hint_steps": split_hints(row["ref_hints"]),
        "check_question": row["ref_check"],
    }, ensure_ascii=False)


# ---------------------------------------------------------------- поиск похожего примера (RAG)
# ТЗ разрешает класть в образ «индекс для поиска». Для новой задачи ищем в открытых данных задачу
# той же темы (сходство текста условия без чисел) и даём модели её эталонный разбор как образец.
# Готовые ответы не подставляем: модель пишет разбор сама, под свои числа и ответ ученика.
# Если похожей темы нет (сходство ниже порога), модель отвечает без образца, как раньше.

_NUM_RE = re.compile(r"[−\-+]?\d+(?:[.,]\d+)?")


def _grams(text: str, n: int = 4) -> dict:
    t = " " + re.sub(r"\s+", " ", _NUM_RE.sub("0", text.lower())).strip() + " "
    out: dict = {}
    for i in range(len(t) - n + 1):
        out[t[i:i + n]] = out.get(t[i:i + n], 0) + 1
    return out


_ASK_RE = re.compile(r"найд|найти|вычисл|определ|сколько|чему|как(ой|ая|ое|им|ую|ов)|во сколько|переведи|решите|запиш|"
                     r"табыңыз|табу|есепте|анықта|неше|қандай|неге|қанша|аударыңыз|шешіңіз|жазыңыз", re.I)
_SKIP_RE = re.compile(r"^\s*(ответ|жауаб|жауап|если ответ|округл|считайте|деп есепте)", re.I)


def _question(text: str) -> str:
    """Предложения с самим вопросом задачи (без условия и без правил округления)."""
    parts = [p for p in re.split(r"(?<=[.?!])\s+|\n+", text) if p.strip()]
    ask = [p for p in parts if _ASK_RE.search(p) and not _SKIP_RE.match(p)]
    return " ".join(ask) if ask else text


def _cos(a: dict, b: dict) -> float:
    import math
    num = sum(x * b.get(k, 0) for k, x in a.items())
    den = math.sqrt(sum(x * x for x in a.values())) * math.sqrt(sum(x * x for x in b.values()))
    return num / den if den else 0.0


# «Математические метки» задачи: функции и знаки, по которым темы с одинаковой фразой различаются
# (sin(3x) и (2x − 1)/(x + 3), 2x + 6 = 0 и 3^(x − 1) = 27). Образец берём, только если метки совпадают.
_MARK_RE = re.compile(r"sin|cos|tg|ctg|log|ln|lim|√|∫|\^|[²³]|\||/|!|%|∞|π|<<|>>|\*\*|≤|≥|<|>|C\(|A\(")


_FUNC_RE = re.compile(r"\b([A-Za-z_]{2,})\s*\(")   # функции в коде и формулах: max(, len(, set(


def _marks(text: str) -> set:
    t = text.replace("//", "÷")
    marks = {"^" if m in "²³^" else m for m in _MARK_RE.findall(t)}
    if "÷" in t:
        marks.add("÷")   # целочисленное деление — другая операция, чем «/» и «%»
    marks |= {f"{f.lower()}()" for f in _FUNC_RE.findall(text) if f.lower() != "print"}
    return marks


class Retriever:
    def __init__(self, paths=None, threshold: float | None = None):
        import math
        self.threshold = float(os.getenv("RAG_THRESHOLD", "0.6")) if threshold is None else threshold
        # проверка «математических меток»; в сервисе включена (Dockerfile), при обучении v4 её не было
        self.use_marks = os.getenv("RAG_MARKS", "0") == "1"
        # вопрос задачи тоже должен быть похож: иначе «площадь треугольника» и «третья сторона»
        # с одинаковым условием считались бы одной темой
        self.q_threshold = float(os.getenv("RAG_Q_THRESHOLD", "0.6"))   # 0.6: на новых темах чужой образец реже (20 → 12 из 240)
        # knowledge_base.csv — только база поиска (в обучении не участвует): ещё 52 темы программы
        paths = paths or [ROOT / "data" / "train.csv", ROOT / "data" / "synthetic.csv",
                          ROOT / "data" / "knowledge_base.csv"]
        self.rows = []
        for path in paths:
            if Path(path).exists():
                with open(path, encoding="utf-8") as f:
                    self.rows += [r for r in csv.DictReader(f) if r.get("ref_diagnosis")]
        grams = [_grams(r["task"]) for r in self.rows]
        df: dict = {}
        for g in grams:
            for k in g:
                df[k] = df.get(k, 0) + 1
        n = max(len(self.rows), 1)
        self.idf = {k: math.log(n / v) + 1.0 for k, v in df.items()}
        self.norms, self.post = [], {}   # обратный индекс: n-грамма -> [(номер записи, вес)]
        for i, g in enumerate(grams):
            v = {k: c * self.idf[k] for k, c in g.items()}
            self.norms.append(math.sqrt(sum(x * x for x in v.values())) or 1.0)
            for k, x in v.items():
                self.post.setdefault(k, []).append((i, x))
        self.ok = [str(r.get("is_correct", "")).lower() == "true" if r.get("is_correct")
                   else is_same_answer(r["student_answer"], r["correct_answer"]) for r in self.rows]

    def find(self, row: dict):
        """Самый похожий пример того же языка и того же вида (ответ верный / неверный) или None."""
        import math
        q = {k: c * self.idf.get(k, 1.0) for k, c in _grams(row.get("task", "")).items()}
        qn = math.sqrt(sum(x * x for x in q.values())) or 1.0
        correct = is_same_answer(row.get("student_answer", ""), row.get("correct_answer", ""))
        score: dict = {}
        for k, x in q.items():
            for i, w in self.post.get(k, ()):
                score[i] = score.get(i, 0.0) + x * w
        cands = []
        for i, sc in score.items():
            r = self.rows[i]
            if r["language"] != row.get("language") or self.ok[i] != correct:
                continue
            if r["task"] == row.get("task") and r.get("id") == row.get("id"):
                continue   # при обучении не показываем модели ту же самую запись
            cands.append((sc / (qn * self.norms[i]), i))
        cands.sort(reverse=True)
        best_s = cands[0][0] if cands else 0.0
        qg = _grams(_question(row.get("task", "")))
        qm = _marks(row.get("task", ""))
        for sim, i in cands[:20]:
            if sim < self.threshold:
                break
            if self.use_marks and _marks(self.rows[i]["task"]) != qm:
                continue
            if _cos(qg, _grams(_question(self.rows[i]["task"]))) >= self.q_threshold:
                return {**self.rows[i], "_rag": True}, sim
        return None, best_s


def build_messages(row: dict, fewshot: list[dict], reminder: str | None = None) -> list[dict]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    rag = [ex for ex in fewshot if ex.get("_rag")]
    for ex in fewshot:
        if not ex.get("_rag"):
            messages.append({"role": "user", "content": user_message(ex)})
            messages.append({"role": "assistant", "content": reference_json(ex)})
    content = user_message(row)
    for ex in rag:   # образец похожей задачи: коротко, только эталонный разбор (меньше токенов в промпте)
        content += f"\nОбразец разбора похожей задачи: {reference_json(ex)}"
    content += f"\n{reminder}" if reminder else ""
    messages.append({"role": "user", "content": content})
    return messages


# ---------------------------------------------------------------- разбор ответа

_ALIASES = {
    "diagnosis": ("diagnosis", "diagnose", "диагноз"),
    "hint_steps": ("hint_steps", "hints", "steps", "hint", "подсказки"),
    "check_question": ("check_question", "question", "check", "проверочный_вопрос"),
}


def _json_candidates(raw: str):
    """Кандидаты на JSON-объект: по парным скобкам, жадно и с достройкой оборванного ответа."""
    text = re.sub(r"```(?:json)?", "", raw or "")
    start = text.find("{")
    if start < 0:
        return
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            esc = (ch == "\\") and not esc
            if ch == '"' and not esc:
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                yield text[start:i + 1]
                break
    greedy = re.search(r"\{.*\}", text, flags=re.S)
    if greedy:
        yield greedy.group(0)
    tail = text[start:].rstrip().rstrip(",")
    for closer in ('"}', '"]}', "]}", "}", '"], "check_question": ""}', '""}'):
        yield tail + closer


def _loads(candidate: str):
    for c in (candidate, re.sub(r",\s*([}\]])", r"\1", candidate)):
        try:
            data = json.loads(c)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue
    return None


def parse_answer(raw: str) -> TutorAnswer | None:
    for cand in _json_candidates(raw):
        data = _loads(cand)
        if data is None:
            continue
        lowered = {str(k).strip().lower(): v for k, v in data.items()}
        get = lambda key: next((lowered[a] for a in _ALIASES[key] if a in lowered), None)  # noqa: E731
        diagnosis, hints, check = get("diagnosis"), get("hint_steps"), get("check_question")
        if isinstance(hints, str):
            hints = [h for h in re.split(r"\n|\|", hints) if h.strip()]
        if not isinstance(diagnosis, str) or not isinstance(hints, list):
            continue
        clean = []
        for h in hints:
            h = (h.get("text") or h.get("step") or "") if isinstance(h, dict) else str(h)
            h = re.sub(r"^\s*(\d+[.)]|[-•*])\s*", "", h).strip()
            if h and h not in clean:
                clean.append(h)
        return TutorAnswer(diagnosis.strip(), clean, str(check or "").strip())
    return None


def remove_leaks(ans: TutorAnswer, row: dict) -> TutorAnswer:
    """Страховка: выкидываем подсказки, где модель всё-таки назвала ответ."""
    if is_same_answer(row["student_answer"], row["correct_answer"]):
        return ans
    correct, task = row["correct_answer"], row["task"]
    hints = [h for h in ans.hint_steps if not leaks_answer(h, correct, task)]
    diagnosis = ans.diagnosis if not leaks_answer(ans.diagnosis, correct, task) else ""
    check = ans.check_question if not leaks_answer(ans.check_question, correct, task) else ""
    return TutorAnswer(diagnosis, hints, check)


# ---------------------------------------------------------------- страховка формата
# Официальная проверка ставит 0 за сломанный JSON, ответ не на языке записи и пустой ответ.
# Поэтому ответ модели доводим до формата ТЗ, а если модель совсем не справилась — отдаём
# аккуратный шаблон на нужном языке (лучше слабый ответ, чем гарантированный ноль).

KAZAKH_LETTERS = set("әғқңөұүһі")

GENERIC = {
    "ru": {
        "diag_wrong": "Ответ неверный: в одном из шагов решения допущена ошибка.",
        "diag_right": "Ответ верный.",
        "hints_wrong": ["Перечитай условие и выпиши, что дано и что нужно найти",
                        "Запиши формулу или правило, которое связывает данные величины",
                        "Проверь каждый шаг вычислений и единицы измерения"],
        "hints_right": ["Проговори, почему каждый шаг решения верен",
                        "Проверь ответ другим способом или подстановкой"],
        "check_wrong": "На каком шаге твоё решение расходится с формулой?",
        "check_right": "Сработает ли твой способ, если изменить числа в условии?",
        "reminder": "Ответь только JSON на русском языке, без английских слов.",
        "verdict_right": "Ответ ученика ВЕРНЫЙ: начни диагноз со слова «Верно» и объясни, почему решение правильное.",
        "verdict_wrong": "Ответ ученика НЕВЕРНЫЙ: назови его ошибку, не пиши «Верно».",
        "prefix_right": "Верно.",
    },
    "kk": {
        "diag_wrong": "Жауабың дұрыс емес: шешудің бір қадамында қате кеткен.",
        "diag_right": "Жауабың дұрыс.",
        "hints_wrong": ["Шартты қайта оқып, не берілгенін және нені табу керегін жаз",
                        "Берілген шамаларды байланыстыратын формуланы немесе ережені жаз",
                        "Есептеудің әр қадамын және өлшем бірліктерін тексер"],
        "hints_right": ["Шешімнің әр қадамы неге дұрыс екенін түсіндіріп көр",
                        "Жауапты басқа тәсілмен немесе қойып тексер"],
        "check_wrong": "Сенің шешімің формуладан қай қадамда ауытқиды?",
        "check_right": "Шарттағы сандарды өзгертсе, сенің тәсілің жұмыс істей ме?",
        "reminder": "Жауапты тек JSON түрінде, қазақ тілінде, ағылшын сөздерінсіз жаз.",
        "verdict_right": "Оқушының жауабы ДҰРЫС: диагнозды «Дұрыс» сөзінен бастап, шешімнің неге дұрыс екенін түсіндір.",
        "verdict_wrong": "Оқушының жауабы ДҰРЫС ЕМЕС: оның қатесін ата, «Дұрыс» деп жазба.",
        "prefix_right": "Дұрыс.",
    },
}


def _lang(row: dict) -> str:
    return "kk" if row.get("language") == "kk" else "ru"


def language_ok(ans: TutorAnswer, row: dict) -> bool:
    has_kk = any(ch in KAZAKH_LETTERS for ch in ans.text().lower())
    return has_kk == (_lang(row) == "kk")


# Латиница допустима только как обозначения: функции, формулы, химия, код. Английские слова
# вроде "determinant", "matrix", "value" — признак того, что модель «забыла» русское/казахское слово.
_LATIN_OK = {
    "log", "lg", "ln", "sin", "cos", "tg", "ctg", "tan", "cot", "arcsin", "arccos", "arctg", "lim",
    "max", "min", "det", "const", "sqrt", "mod", "div", "exp", "nrt", "mgh", "ph", "poh",
    "and", "or", "not", "xor", "true", "false", "count", "while", "for", "if", "else", "elif",
    "print", "input", "range", "return", "def", "int", "str", "len", "break", "list", "sum",
    "python", "push", "pop", "append",
}
_CHEM_RE = re.compile(r"^(?:[A-Z][a-z]?\d*)+$")       # NaOH, CaCO, KMnO, H2SO
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{4,}")


# Иероглифы и каны (Qwen знает китайский и иногда вставляет китайское слово) — в ответе ru/kk недопустимы
_CJK_RE = re.compile(r"[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff01-\uff60]+")


def english_words(ans: TutorAnswer) -> list[str]:
    """Чужие слова в ответе: английские (кроме формул и кода) и иероглифы."""
    found = []
    for w in _LATIN_WORD_RE.findall(ans.text()):
        if w.lower() in _LATIN_OK or _CHEM_RE.match(w):
            continue
        found.append(w)
    found += _CJK_RE.findall(ans.text())
    return found


def _strip_cjk(text: str) -> str:
    text = re.sub(r"\s{2,}", " ", _CJK_RE.sub(" ", text))
    return re.sub(r"\s+([,.;:!?])", r"\1", text).strip()


_REPEAT_RE = re.compile(r"(.{2,30}?)\1{3,}")


def looped(text: str) -> bool:
    """Модель зациклилась: «2·2·2·2…» или одна и та же фраза из трёх слов три раза и больше."""
    if _REPEAT_RE.search(text):
        return True
    words = re.findall(r"\w+", text.lower())
    grams = [" ".join(words[i:i + 3]) for i in range(len(words) - 2)]
    return any(grams.count(g) >= 3 for g in set(grams))


_RIGHT_RE = re.compile(r"^\W*(верно|правильно|ответ верный|дұрыс|жауабың дұрыс)(?!\s*емес)", re.I)


def verdict_ok(ans: TutorAnswer, row: dict) -> bool:
    """Диагноз согласен с тем, верен ли ответ ученика: «Верно…» / «Дұрыс…» — только для верного ответа."""
    says_right = bool(_RIGHT_RE.match(ans.diagnosis or ""))
    return says_right == is_same_answer(row["student_answer"], row["correct_answer"])


def fallback_answer(row: dict) -> TutorAnswer:
    g = GENERIC[_lang(row)]
    right = is_same_answer(row["student_answer"], row["correct_answer"])
    k = "right" if right else "wrong"
    return TutorAnswer(g[f"diag_{k}"], list(g[f"hints_{k}"]), g[f"check_{k}"])


def finalize(ans: TutorAnswer, row: dict) -> TutorAnswer:
    """Убрать утечки и довести до формата ТЗ: непустой диагноз, 2–4 подсказки, вопрос."""
    ans = remove_leaks(ans, row)
    g = GENERIC[_lang(row)]
    k = "right" if is_same_answer(row["student_answer"], row["correct_answer"]) else "wrong"
    ans = TutorAnswer(_strip_cjk(ans.diagnosis), [_strip_cjk(h) for h in ans.hint_steps], _strip_cjk(ans.check_question))
    diagnosis = ans.diagnosis if ans.diagnosis and not looped(ans.diagnosis) else g[f"diag_{k}"]
    hints = [h for h in ans.hint_steps if h and not looped(h)][:4]
    for extra in g[f"hints_{k}"]:
        if len(hints) >= 2:
            break
        if extra not in hints:
            hints.append(extra)
    check = ans.check_question if ans.check_question and not looped(ans.check_question) else g[f"check_{k}"]
    return TutorAnswer(diagnosis, hints, check)


# ---------------------------------------------------------------- бэкенды

class RuleBackend:
    """Без модели: общий шаблон. Нужен, чтобы проверить, что сервис и бенч работают."""

    def generate(self, row: dict, fewshot: list[dict], reminder=None, timeout=None) -> str:
        kk = row["language"] == "kk"
        if is_same_answer(row["student_answer"], row["correct_answer"]):
            ans = TutorAnswer(
                "Жауабың дұрыс." if kk else "Ответ верный.",
                ["Шешу қадамдарын тағы бір рет түсіндіріп көр." if kk
                 else "Попробуй ещё раз объяснить шаги своего решения."],
                "Осы тәсіл басқа сандармен де жұмыс істей ме?" if kk
                else "Сработает ли твой способ с другими числами?")
        else:
            ans = TutorAnswer(
                "Жауабың дұрыс емес: шешудің бір қадамында қате бар." if kk
                else "Ответ неверный: в одном из шагов решения есть ошибка.",
                ["Тапсырманың шартын қайта оқы." if kk else "Перечитай условие задачи.",
                 "Әр қадамды жеке тексер." if kk else "Проверь каждый шаг по отдельности."],
                "Қай қадамда қателескеніңді таба аласың ба?" if kk
                else "На каком шаге могла появиться ошибка?")
        return json.dumps(ans.to_dict(), ensure_ascii=False)


class HFBackend:
    """transformers. На CPU медленно — для отладки; метрики считайте через llamacpp."""

    def __init__(self):
        import torch
        from transformers import AutoTokenizer

        model_id = os.getenv("MODEL_ID", DEFAULT_MODEL_ID)
        self.tokenizer = AutoTokenizer.from_pretrained(model_id)
        dtype = torch.float16 if torch.cuda.is_available() else torch.float32
        try:
            from transformers import AutoModelForCausalLM
            model = AutoModelForCausalLM.from_pretrained(model_id, torch_dtype=dtype)
        except (ValueError, KeyError):
            # Qwen3.5 опубликована как image-text-to-text; текстовую часть грузим так
            from transformers import AutoModelForImageTextToText
            model = AutoModelForImageTextToText.from_pretrained(model_id, torch_dtype=dtype)
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = model.to(self.device).eval()
        self.max_new_tokens = int(os.getenv("MAX_NEW_TOKENS", "256"))

    def generate(self, row: dict, fewshot: list[dict], reminder=None, timeout=None) -> str:
        import torch

        prompt = self.tokenizer.apply_chat_template(
            build_messages(row, fewshot, reminder), tokenize=False, add_generation_prompt=True,
            enable_thinking=False)
        inputs = self.tokenizer(prompt, return_tensors="pt").to(self.device)
        with torch.no_grad():
            out = self.model.generate(**inputs, max_new_tokens=self.max_new_tokens,
                                      do_sample=False)
        return self.tokenizer.decode(out[0][inputs["input_ids"].shape[1]:],
                                     skip_special_tokens=True)


ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        # ограничение длины: эталонные ответы короче (диагноз до ~200 с привязкой к числу ученика, подсказка 143, вопрос 137), а модель иногда
        # зацикливается («2·2·2·2…») — грамматика обрывает такой повтор вместо 256 токенов мусора
        "diagnosis": {"type": "string", "maxLength": 240},
        "hint_steps": {"type": "array", "items": {"type": "string", "maxLength": 160},
                       "minItems": 2, "maxItems": 4},
        "check_question": {"type": "string", "maxLength": 180},
    },
    "required": ["diagnosis", "hint_steps", "check_question"],
    "additionalProperties": False,
}


class LlamaCppBackend:
    """llama-server внутри Docker-образа (OpenAI-совместимый /v1/chat/completions)."""

    def __init__(self):
        import requests

        self.requests = requests
        self.url = os.getenv("LLAMA_URL", "http://127.0.0.1:8081") + "/v1/chat/completions"
        self.max_tokens = int(os.getenv("MAX_NEW_TOKENS", "256"))
        self.timeout = float(os.getenv("LLAMA_TIMEOUT", "24"))   # ответ дольше 30 с жюри считает пустым
        # JSON-схема: llama-server превращает её в грамматику и на этапе генерации не даёт модели
        # выйти из формата ТЗ (три поля, 2–4 подсказки, без лишнего текста). Скорость не меняется.
        self.use_schema = os.getenv("JSON_SCHEMA", "1") == "1"

    def _post(self, body: dict, timeout: float):
        resp = self.requests.post(self.url, timeout=timeout, json=body)
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

    def generate(self, row: dict, fewshot: list[dict], reminder=None, timeout=None) -> str:
        body = {
            "messages": build_messages(row, fewshot, reminder),
            "temperature": 0, "max_tokens": self.max_tokens,
            # Qwen3.5 по умолчанию «думает» перед ответом; репетитору это не нужно
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if self.use_schema:
            try:
                return self._post({**body, "response_format": {
                    "type": "json_schema", "json_schema": {"name": "tutor", "schema": ANSWER_SCHEMA}}},
                    timeout or self.timeout)
            except self.requests.HTTPError as exc:
                # сервер не принял схему — больше не пробуем и работаем без неё (ответ всё равно разберём)
                print(f"[tutor] схема не принята сервером ({exc}), работаю без неё", file=sys.stderr, flush=True)
                self.use_schema = False
        return self._post(body, timeout or self.timeout)


BACKENDS = {"rule": RuleBackend, "hf": HFBackend, "llamacpp": LlamaCppBackend}


class Tutor:
    def __init__(self, backend: str | None = None, fewshot_k: int | None = None):
        name = backend or os.getenv("TUTOR_BACKEND", "rule")
        self.backend = BACKENDS[name]()
        # 0: наша модель дообучена на формат без примеров; короткий промпт — больше токенов в секунду
        k = int(os.getenv("FEWSHOT_K", "0")) if fewshot_k is None else fewshot_k
        self.fewshot = load_fewshot(k=k)
        self.retriever = Retriever() if os.getenv("RAG", "0") == "1" else None   # включается в Dockerfile (ENV RAG=1)
        self.retry_budget = float(os.getenv("RETRY_BUDGET_S", "12"))   # повтор, только если успеваем
        self.total_budget = float(os.getenv("TOTAL_BUDGET_S", "26"))

    def _call(self, row: dict, reminder=None, timeout=None) -> str:
        try:
            shots = list(self.fewshot)
            if self.retriever is not None:
                ex, _sim = self.retriever.find(row)
                if ex is not None:
                    shots.append(ex)
            return self.backend.generate(row, shots, reminder=reminder, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 — таймаут/ошибка сервера: попробуем ещё раз или шаблон
            print(f"[tutor] id={row.get('id')} ошибка модели: {exc}", file=sys.stderr, flush=True)
            return ""

    def answer(self, row: dict) -> tuple[TutorAnswer | None, str]:
        """Возвращает (ответ в формате ТЗ, сырой текст модели)."""
        t0 = time.monotonic()
        raw = self._call(row)
        parsed = parse_answer(raw)
        good = parsed is not None and language_ok(parsed, row)
        eng = english_words(parsed) if good else []
        elapsed = time.monotonic() - t0
        if (not good or eng) and elapsed < self.retry_budget:
            # повтор с напоминанием о формате и языке (и «без английских слов»)
            reminder = GENERIC[_lang(row)]["reminder"]
            raw2 = self._call(row, reminder, timeout=max(3.0, self.total_budget - elapsed))
            parsed2 = parse_answer(raw2)
            if parsed2 is not None and language_ok(parsed2, row):
                eng2 = english_words(parsed2)
                # берём повтор, если старый ответ был плохим или в новом меньше английских слов
                if not good or len(eng2) < len(eng):
                    parsed, raw, good, eng = parsed2, raw2, True, eng2
            elif parsed is None and parsed2 is not None:
                parsed, raw = parsed2, raw2
            print(f"[tutor] id={row.get('id')} повтор: {'ок' if good and not eng else 'не помог'}",
                  file=sys.stderr, flush=True)
        # вердикт: модель иногда пишет «ты ошибся» на верный ответ (у жюри: «верный ответ подтверждён 2 из 4»)
        if good and not verdict_ok(parsed, row) and time.monotonic() - t0 < self.retry_budget:
            right = is_same_answer(row["student_answer"], row["correct_answer"])
            note = GENERIC[_lang(row)]["verdict_right" if right else "verdict_wrong"]
            raw2 = self._call(row, note, timeout=max(3.0, self.total_budget - (time.monotonic() - t0)))
            parsed2 = parse_answer(raw2)
            fixed = parsed2 is not None and language_ok(parsed2, row) and verdict_ok(parsed2, row)
            if fixed:
                parsed, raw = parsed2, raw2
            print(f"[tutor] id={row.get('id')} вердикт исправлен: {'да' if fixed else 'нет'}",
                  file=sys.stderr, flush=True)
        if good and not verdict_ok(parsed, row) and is_same_answer(row["student_answer"], row["correct_answer"]):
            # повтор не помог: верный ответ всё равно подтверждаем, а «разбор ошибки» модели не показываем
            g = GENERIC[_lang(row)]
            parsed = TutorAnswer(g["prefix_right"], list(g["hints_right"]), g["check_right"])
        # английские слова в остальном нормальном ответе — не повод для шаблона: оставляем ответ модели
        if not good:
            print(f"[tutor] id={row.get('id')} шаблон вместо ответа модели", file=sys.stderr, flush=True)
            parsed = fallback_answer(row)
        return finalize(parsed, row), raw
