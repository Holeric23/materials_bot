FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY telegram_bot.py ./
COPY ["ПРОЩЕ — Чек-лист резюме.pdf", "ПРОЩЕ — 50 мест для поиска работы.pdf", "ПРОЩЕ_—_10_промптов_для_сопроводительных_писем.pdf", "./"]

USER 65534:65534
CMD ["python", "telegram_bot.py"]
