# Короткая повторная проверка на Windows (≈5 минут)

Команда залила исправление концов строк (коммит 375816f: `.gitattributes` + строка в Dockerfile). Нужно убедиться, что ОБЫЧНЫЙ `git clone` на Windows теперь запускается. Полный бенч не нужен.

Правила те же: ничего не коммить и не пушь, в конце удали только свой контейнер `tutor-win2` и образ `ai-tutor:win2`. Работай в Git Bash.

1. Свежий клон обычной командой, без `-c core.autocrlf=false` (важно: именно так, как клонирует обычный пользователь Windows):
   ```bash
   cd ~ && rm -rf ai-hackathon-check && git clone https://github.com/bigmac0056/ai-hackathon-macwin ai-hackathon-check && cd ai-hackathon-check && git log --oneline -1 && git config --get core.autocrlf
   ```
   Коммит должен быть `375816f` или новее.

2. Концы строк — должно быть БЕЗ «CRLF»:
   ```bash
   file docker/entrypoint.sh prompts/system.txt app/tutor.py && git status --short
   ```
   `git status` должен быть пустым.

3. Модель — возьми уже скачанную из прошлого клона:
   ```bash
   cp ~/ai-hackathon-macwin-lf/models/model.gguf models/ 2>/dev/null || cp ~/ai-hackathon-macwin/models/model.gguf models/ && sha256sum models/model.gguf
   ```
   Ожидается `f36e0ee5e41af50ab71121e3e3f64743dbe3b9cddcf6cf15f4bd79734d9cef96`.

4. Сборка и запуск как у жюри, затем один запрос:
   ```bash
   docker build -t ai-tutor:win2 . && docker rm -f tutor-win2 2>/dev/null; docker run -d --name tutor-win2 -p 8000:8000 --cpuset-cpus=0-3 --cpus=4 --memory=8g --memory-swap=8g --read-only --tmpfs /tmp:size=512m ai-tutor:win2 && sleep 15 && docker ps -a --filter name=tutor-win2 --format '{{.Status}}' && curl -s localhost:8000/tutor -H 'Content-Type: application/json' -d '{"subject":"math","language":"ru","task":"Решите уравнение 3x + 5 = 20.","correct_answer":"5","student_answer":"8"}'
   ```
   Контейнер должен быть `Up`, ответ — JSON с diagnosis, hint_steps, check_question. Если контейнер упал — пришли `docker logs tutor-win2`.

5. Убери за собой: `docker rm -f tutor-win2 && docker rmi ai-tutor:win2`. Папку `~/ai-hackathon-check` можно удалить.

Ответь коротко: коммит, вывод `file`, статус контейнера и ответ на запрос.
