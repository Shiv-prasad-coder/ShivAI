# ShivAI container image.
#   docker build -t shivai .
#   docker run -p 8501:8501 shivai      -> http://localhost:8501
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

# libgomp: needed by llama.cpp (the AI model)
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Run as a normal user, not root
RUN useradd --create-home --uid 1000 shivai
WORKDIR /app
RUN chown shivai:shivai /app

# Packages first, so this layer is reused when only the code changes
COPY requirements.txt .
RUN pip install -r requirements.txt

USER shivai
COPY --chown=shivai:shivai . .

EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4)"

CMD ["python", "-m", "streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0"]
