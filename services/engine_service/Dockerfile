FROM python:3.13-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

COPY services/engine_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared/ ./shared/
COPY services/__init__.py ./services/__init__.py
COPY services/engine_service/ ./services/engine_service/

RUN adduser --disabled-password --gecos "" appuser
USER appuser

EXPOSE 8003
CMD ["uvicorn", "services.engine_service.main:app", "--host", "0.0.0.0", "--port", "8003"]
