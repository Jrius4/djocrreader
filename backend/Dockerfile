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

# PaddleOCR is an optional second OCR engine, installed only here because it
# has no macOS x86_64 wheel. Its own layer so the base image still rebuilds
# quickly when only requirements.txt changes.
COPY requirements-paddle.txt .
RUN pip install --no-cache-dir -r requirements-paddle.txt \
    -i https://www.paddlepaddle.org.cn/packages/stable/cpu/ \
    --extra-index-url https://pypi.org/simple

# paddlex pulls in the full opencv-contrib-python, which links against
# libGL — unlike the headless OpenCV this project uses directly. Installed
# after the pip layers so editing it does not invalidate the (slow) PaddleOCR
# install above.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    && rm -rf /var/lib/apt/lists/*

COPY . .

EXPOSE 8034

CMD ["python", "manage.py", "runserver", "0.0.0.0:8034"]
