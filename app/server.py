"""HTTP-сервис репетитора: POST /tutor.

Запуск: uvicorn app.server:app --host 0.0.0.0 --port 8000
"""

import os
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app.tutor import Tutor, fallback_answer

app = FastAPI(title="AI Tutor")
# демо-сайт команды может работать на другом адресе (например, localhost:3000) — разрешаем ему запросы
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])
tutor = Tutor()


class TutorRequest(BaseModel):
    id: str | int | None = None
    subject: str
    language: str
    task: str
    correct_answer: str
    student_answer: str


STATIC = Path(__file__).parent / "static"


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
@app.get("/demo", response_class=HTMLResponse, include_in_schema=False)
def demo():
    """Страница для живого демо: форма -> POST /tutor."""
    backend = os.getenv("TUTOR_BACKEND", "rule")
    return (STATIC / "index.html").read_text(encoding="utf-8").replace(
        "<body>", f'<body data-backend="{backend}">'
    )


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tutor")
def answer(req: TutorRequest, response: Response):
    parsed, _ = tutor.answer(req.model_dump())
    if parsed is None:
        # формат сломан: возвращаем пустой ответ, проверка засчитает 0
        return {"diagnosis": "", "hint_steps": [], "check_question": ""}
    backend = os.getenv("TUTOR_BACKEND", "rule")
    response.headers["X-Tutor-Source"] = (
        "template" if backend == "rule" or parsed == fallback_answer(req.model_dump()) else backend
    )
    return parsed.to_dict()


app.mount("/", StaticFiles(directory=STATIC), name="assets")
