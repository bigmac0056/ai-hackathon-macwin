# Образ решения команды. Базовый образ организатора уже содержит llama.cpp (CPU),
# Python с зависимостями сервиса и базовую модель Qwen3.5-0.8B (/opt/models/base.gguf).
# Сборка базового образа — base/Dockerfile.
ARG BASE_IMAGE=ghcr.io/pavlentiyys/ai-hackathon-base:latest
FROM ${BASE_IMAGE}

WORKDIR /srv/tutor
COPY requirements.txt .
RUN pip3 install --no-cache-dir --break-system-packages -r requirements.txt

COPY app/ app/
COPY prompts/ prompts/
COPY data/train.csv data/train.csv
# наши синтетические примеры: по ним сервис тоже ищет похожую задачу (RAG)
COPY data/synthetic.csv data/synthetic.csv
COPY data/knowledge_base.csv data/knowledge_base.csv
COPY models/model.gguf models/model.gguf
COPY scripts/model.py scripts/model.py
RUN python3 scripts/model.py --check
COPY docker/entrypoint.sh /entrypoint.sh
# убираем CR на случай клона на Windows с CRLF (иначе «/usr/bin/env: 'bash\r'»)
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh

# LLAMA_ARG_CACHE_RAM=0: llama-server по умолчанию копит кэш промптов в ОЗУ до 8 ГБ —
# при лимите 8 ГБ его убивает OOM примерно на 120-м запросе, и дальше идут только шаблоны.
# RAG_THRESHOLD=0.55 и RAG_MARKS=1: образец берём при сходстве от 0,55, но только если совпадают
# «математические метки» (sin, log, /, степень…) — меньше образцов чужой темы (проверка: убирали тему из базы).
# ANALYZE=1 (v2): строка «Анализ ответа ученика» в промпте — каким действием с числами условия получен
# неверный ответ (app/analyze.py). Модель v5 обучена на неё опираться.
ENV TUTOR_BACKEND=llamacpp \
    MODEL_PATH=/srv/tutor/models/model.gguf \
    LLAMA_URL=http://127.0.0.1:8081 \
    LLAMA_THREADS=4 \
    RAG=1 \
    RAG_THRESHOLD=0.55 \
    RAG_MARKS=1 \
    ANALYZE=1 \
    LLAMA_ARG_CACHE_RAM=0

EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
