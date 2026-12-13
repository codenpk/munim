FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY bench ./bench
ENV PORT=8080 DATA_FILE=/tmp/store.json
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}
