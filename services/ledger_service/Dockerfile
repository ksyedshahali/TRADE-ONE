FROM python:3.13-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

COPY services/ledger_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY shared/ ./shared/
COPY services/__init__.py ./services/__init__.py
COPY services/ledger_service/ ./services/ledger_service/

RUN adduser --disabled-password --gecos "" appuser
USER appuser

EXPOSE 8005
CMD ["uvicorn", "services.ledger_service.main:app", "--host", "0.0.0.0", "--port", "8005"]
