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


def user_message(row: dict) -> str:
    return (
        f"Язык: {row['language']}\nПредмет: {row['subject']}\n"
        f"Задача: {row['task']}\nВерный ответ: {row['correct_answer']}\n"
        f"Ответ ученика: {row['student_answer']}"
    )


def reference_json(row: dict) -> str:
    return json.dumps({
        "diagnosis": row["ref_diagnosis"],
        "hint_steps": [s.strip() for s in row["ref_hints"].split("|") if s.strip()],
        "check_question": row["ref_check"],
    }, ensure_ascii=False)


def build_messages(row: dict, fewshot: list[dict], reminder: str | None = None) -> list[dict]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for ex in fewshot:
        messages.append({"role": "user", "content": user_message(ex)})
        messages.append({"role": "assistant", "content": reference_json(ex)})
    content = user_message(row) + (f"\n{reminder}" if reminder else "")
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
    diagnosis = ans.diagnosis or g[f"diag_{k}"]
    hints = [h for h in ans.hint_steps if h][:4]
    for extra in g[f"hints_{k}"]:
        if len(hints) >= 2:
            break
        if extra not in hints:
            hints.append(extra)
    check = ans.check_question or g[f"check_{k}"]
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


class LlamaCppBackend:
    """llama-server внутри Docker-образа (OpenAI-совместимый /v1/chat/completions)."""

    def __init__(self):
        import requests

        self.requests = requests
        self.url = os.getenv("LLAMA_URL", "http://127.0.0.1:8081") + "/v1/chat/completions"
        self.max_tokens = int(os.getenv("MAX_NEW_TOKENS", "256"))
        self.timeout = float(os.getenv("LLAMA_TIMEOUT", "24"))   # ответ дольше 30 с жюри считает пустым

    def generate(self, row: dict, fewshot: list[dict], reminder=None, timeout=None) -> str:
        resp = self.requests.post(self.url, timeout=timeout or self.timeout, json={
            "messages": build_messages(row, fewshot, reminder),
            "temperature": 0, "max_tokens": self.max_tokens,
            # Qwen3.5 по умолчанию «думает» перед ответом; репетитору это не нужно
            "chat_template_kwargs": {"enable_thinking": False},
        })
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]


BACKENDS = {"rule": RuleBackend, "hf": HFBackend, "llamacpp": LlamaCppBackend}


class Tutor:
    def __init__(self, backend: str | None = None, fewshot_k: int | None = None):
        name = backend or os.getenv("TUTOR_BACKEND", "rule")
        self.backend = BACKENDS[name]()
        # 0: наша модель дообучена на формат без примеров; короткий промпт — больше токенов в секунду
        k = int(os.getenv("FEWSHOT_K", "0")) if fewshot_k is None else fewshot_k
        self.fewshot = load_fewshot(k=k)
        self.retry_budget = float(os.getenv("RETRY_BUDGET_S", "12"))   # повтор, только если успеваем
        self.total_budget = float(os.getenv("TOTAL_BUDGET_S", "26"))

    def _call(self, row: dict, reminder=None, timeout=None) -> str:
        try:
            return self.backend.generate(row, self.fewshot, reminder=reminder, timeout=timeout)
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
        # английские слова в остальном нормальном ответе — не повод для шаблона: оставляем ответ модели
        if not good:
            print(f"[tutor] id={row.get('id')} шаблон вместо ответа модели", file=sys.stderr, flush=True)
            parsed = fallback_answer(row)
        return finalize(parsed, row), raw
