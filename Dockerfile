FROM python:3.12-slim
WORKDIR /app
ENV OMP_NUM_THREADS=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    INCIDENT_MODEL=/app/model/router.pt \
    INCIDENT_BIND=0.0.0.0
COPY requirements.txt .
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.9.1 \
    && pip install --no-cache-dir -r requirements.txt
COPY incident_routing incident_routing
COPY scripts/serve scripts/serve
RUN python -m incident_routing.train --output /app/model/router.pt --report /app/model/evaluation.json \
    && useradd --uid 10001 --no-create-home app
USER 10001
EXPOSE 5088
CMD ["scripts/serve"]
