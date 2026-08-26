FROM python:3.11-slim

# pytesseract is only a wrapper — the tesseract binary must be present, or
# every scan fails at runtime with TesseractNotFoundError.
# opencv-python-headless still needs libgomp1 and libglib2.0-0.
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    libgomp1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8034

CMD ["python", "manage.py", "runserver", "0.0.0.0:8034"]
