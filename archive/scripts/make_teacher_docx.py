"""Word-файл для вычитки казахских текстов синтетики учителем казахского языка.
Каждой фразе — номер; карта номеров сохраняется в teacher_map.json, чтобы перенести правки в генератор.
Запуск: python make_teacher_docx.py synthetic.csv ../drafts/Казахские_тексты_на_проверку.docx
"""
import csv
import os
import json
import sys
import zipfile
from xml.sax.saxutils import escape

rows = list(csv.DictReader(open(sys.argv[1], encoding="utf-8")))
out = sys.argv[2]
SKIP_TOPICS = int(sys.argv[3]) if len(sys.argv) > 3 else 0   # пропустить первые темы (уже отправлены)
MAP_FILE = sys.argv[4] if len(sys.argv) > 4 else "teacher_map.json"


def pick(topic, lang, correct):
    for r in rows:
        if r["topic"] == topic and r["language"] == lang and r["is_correct"] == correct:
            return r
    return None


topics = list(dict.fromkeys(r["topic"] for r in rows))[SKIP_TOPICS:]
items, mapping = [], {}
n = int(sys.argv[5]) if len(sys.argv) > 5 else SKIP_TOPICS * 10   # с какого номера продолжать нумерацию
for ti, topic in enumerate(topics, SKIP_TOPICS + 1):
    kk_bad, ru_bad = pick(topic, "kk", "false"), pick(topic, "ru", "false")
    kk_good, ru_good = pick(topic, "kk", "true"), pick(topic, "ru", "true")
    entries = [("Есептің шарты (условие)", kk_bad["task"], ru_bad["task"], ("task", None))]
    for label, kk, ru, kind in (("Қате жауап", kk_bad, ru_bad, "bad"), ("Дұрыс жауап", kk_good, ru_good, "good")):
        if not kk:
            continue
        kh, rh = kk["ref_hints"].split(" | "), ru["ref_hints"].split(" | ")
        entries.append((f"{label}: диагноз", kk["ref_diagnosis"], ru["ref_diagnosis"], (kind, "diag")))
        for i, (a, b) in enumerate(zip(kh, rh), 1):
            entries.append((f"{label}: кеңес {i}", a, b, (kind, f"hint{i}")))
        entries.append((f"{label}: тексеру сұрағы", kk["ref_check"], ru["ref_check"], (kind, "check")))
    if os.environ.get("TASKS_ONLY"):          # только условия задач (разборы уже проверены)
        entries = entries[:1]
    items.append(("topic", f"{ti}. {topic}"))
    for where, kk, ru, key in entries:
        n += 1
        items.append(("row", n, where, kk, ru))
        mapping[n] = {"topic": topic, "kind": key[0], "field": key[1], "kk": kk}


def p(text, bold=False, size=None):
    rpr = ""
    if bold or size:
        rpr = "<w:rPr>" + ("<w:b/>" if bold else "") + (f'<w:sz w:val="{size}"/>' if size else "") + "</w:rPr>"
    return f'<w:p><w:r>{rpr}<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def cell(text, width, bold=False, shade=None):
    sh = f'<w:shd w:val="clear" w:color="auto" w:fill="{shade}"/>' if shade else ""
    return (f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{sh}</w:tcPr>'
            f'{p(text, bold, 18)}</w:tc>')


W = [600, 1700, 5000, 4200, 3800]
head = ["№", "Қай жері", "Қазақша мәтін (тексеру керек)", "Орысша мағынасы (сандар басқа болуы мүмкін)", "Түзету (дұрыс болса — бос қалдырыңыз)"]
borders = ('<w:tblBorders>' + "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
                                         for s in ("top", "left", "bottom", "right", "insideH", "insideV")) + '</w:tblBorders>')
grid = "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in W) + "</w:tblGrid>"
tbl = [f'<w:tbl><w:tblPr><w:tblW w:w="{sum(W)}" w:type="dxa"/><w:tblLayout w:type="fixed"/>{borders}</w:tblPr>{grid}',
       '<w:tr>' + "".join(cell(h, w, True, "DDDDDD") for h, w in zip(head, W)) + '</w:tr>']
for it in items:
    if it[0] == "topic":
        tbl.append(f'<w:tr><w:tc><w:tcPr><w:tcW w:w="{sum(W)}" w:type="dxa"/><w:gridSpan w:val="5"/><w:shd w:val="clear" w:color="auto" w:fill="EEF3FF"/></w:tcPr>{p(it[1], True, 20)}</w:tc></w:tr>')
    else:
        _, num, where, kk, ru = it
        tbl.append('<w:tr>' + cell(str(num), W[0]) + cell(where, W[1]) + cell(kk, W[2]) + cell(ru, W[3], shade="F7F7F7") + cell("", W[4]) + '</w:tr>')
tbl.append('</w:tbl>')

intro = [
    p("Қазақша мәтіндерді тексеру — ИИ-репетитор жобасы (AI Hackathon 2026)", True, 28),
    p("Сәлеметсіз бе! Бұл — мектеп оқушысына қатесін түсіндіретін ИИ-репетиторды үйрету үшін жазылған мәтіндер. "
      "Әр жолда қазақша мәтін және оның орысша мағынасы бар. Өтінеміз, тексеріңіз:"),
    p("• грамматика мен жалғаулар дұрыс па;"),
    p("• мұғалім оқушыға осылай айтар ма еді, әлде аударма сияқты естіле ме;"),
    p("• терминдер (анықтауыш, үдеу, кедергі т.б.) мектеп оқулықтарындағыдай ма."),
    p("Дұрыс болса — «Түзету» бағанын бос қалдырыңыз. Қате болса — дұрыс нұсқасын жазыңыз. "
      "Немесе жай ғана хабарлама жіберіңіз: «№ 15 — былай жазу керек: …»."),
    p("Сандар мен формулаларды (a₁, T = 2π·√(m/k) т.б.) өзгертпеңіз — тек сөздерді тексеріңіз. "
      "Уақыт аз болса, тақырыптарды ретімен тексеріңіз: әр тақырып — шамамен 3 минут."),
    p("Кратко по-русски: это тексты для обучения ИИ-репетитора. Проверьте грамматику, естественность и термины. "
      "Если фраза верна — оставьте колонку «Түзету» пустой, если нет — впишите правильный вариант или пришлите номер и исправление сообщением. "
      "Числа и формулы не трогайте."),
    p(""),
]
body = "".join(intro) + "".join(tbl)
sect = '<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/><w:pgMar w:top="720" w:right="720" w:bottom="720" w:left="720" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>'
doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
       f'<w:body>{body}{sect}</w:body></w:document>')
ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      '<Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
      '</Types>')
rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>')
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", ct)
    z.writestr("_rels/.rels", rels)
    z.writestr("word/document.xml", doc)
json.dump(mapping, open(MAP_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"фразы до №{n}, тем: {len(topics)} -> {out}")
