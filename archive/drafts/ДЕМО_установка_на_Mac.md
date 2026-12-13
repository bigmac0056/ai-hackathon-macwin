# Как поднять демо на своём Mac (Apple Silicon: M1–M4)

Сделать **заранее, дома, с интернетом**: скачается ~2,5 ГБ. На площадке интернет уже не нужен.
Время: 15–20 минут, из них 10 — ожидание загрузки.

## 1. Установить Docker Desktop
1. Скачать с https://www.docker.com/products/docker-desktop/ → **Download for Mac — Apple Silicon**.
2. Установить, запустить, дождаться зелёного «Engine running» внизу окна.
3. Settings → Resources: **CPUs не меньше 4, Memory не меньше 8 GB** → Apply & restart.

## 2. Скачать проект и модель (Терминал)
```bash
cd ~ && git clone https://github.com/bigmac0056/ai-hackathon-macwin && cd ai-hackathon-macwin
```
```bash
curl -L -o models/model.gguf https://github.com/bigmac0056/ai-hackathon-macwin/releases/download/v1.0/model.gguf && shasum -a 256 models/model.gguf
```
Должно напечатать `f36e0ee5e41af50ab71121e3e3f64743dbe3b9cddcf6cf15f4bd79734d9cef96`. Если другое — скачать ещё раз.

(Если `git` не установлен, Mac сам предложит установить Command Line Tools — согласиться и повторить команду.)

## 3. Собрать образ (2–5 минут, качает базовый образ)
```bash
cd ~/ai-hackathon-macwin && docker build -t ai-tutor:latest .
```
В конце должно быть без красных ошибок.

## 4. Запустить и проверить
```bash
docker rm -f tutor-demo 2>/dev/null; docker run -d --name tutor-demo -p 8000:8000 --cpus=4 --memory=8g ai-tutor:latest
```
Подождать 10 секунд и открыть в браузере: **http://localhost:8000/demo**
Нажать любой готовый пример — ответ должен прийти за 1–2 секунды.

## 5. Перед выступлением (на площадке, интернет не нужен)
1. Зарядить Mac. Запустить Docker Desktop, дождаться «Engine running».
2. В Терминале:
   ```bash
   docker start tutor-demo
   ```
3. Открыть http://localhost:8000/demo и сделать один запрос — «прогреть» модель.
4. Задачи для показа — в файле ПИТЧ.md, раздел «Задачи для демо».

## Если что-то не работает
- `Cannot connect to the Docker daemon` — Docker Desktop не запущен: открыть его и подождать.
- Страница не открывается — подождать ещё 10–20 секунд после запуска и обновить.
- Посмотреть, что случилось: `docker logs tutor-demo`
- Начать заново: повторить команду из шага 4.
