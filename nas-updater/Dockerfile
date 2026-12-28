# Official Playwright image: Python + Chromium + all browser libraries already inside
FROM mcr.microsoft.com/playwright/python:v1.65.3-noble
ENV PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir playwright==1.65.3 anthropic==2.17.0 requests==2.32.5 tzdata
WORKDIR /app
COPY updater.py merge.py /app/
CMD ["python", "/app/updater.py"]
