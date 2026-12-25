FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY consult_ai ./consult_ai
COPY config ./config
EXPOSE 8080
# Mount your own profile at /app/config/consultant.json, or the example profile is used.
# Set WEBHOOK_SECRET, and LLM_PROVIDER plus its API key if you want model output (see .env.example).
CMD ["python", "-m", "consult_ai", "serve", "--host", "0.0.0.0", "--port", "8080"]
