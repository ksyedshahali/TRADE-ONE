FROM python:3.13-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

COPY services/auth_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared/ ./shared/
COPY alembic.ini ./alembic.ini
COPY alembic/ ./alembic/
COPY services/__init__.py ./services/__init__.py
COPY services/auth_service/ ./services/auth_service/

RUN adduser --disabled-password --gecos "" appuser
USER appuser

EXPOSE 8001
CMD ["uvicorn", "services.auth_service.main:app", "--host", "0.0.0.0", "--port", "8001"]
