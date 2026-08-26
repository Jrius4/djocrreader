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

# paddlex pulls in the full opencv-contrib-python alongside the headless wheel
# from requirements.txt. Both distributions own the same cv2 files, so remove
# every OpenCV wheel before installing one known-good Paddle-compatible build.
# Reinstalling after all removals avoids one uninstall deleting files belonging
# to the distribution that is meant to remain.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    && rm -rf /var/lib/apt/lists/* \
    && pip uninstall -y \
        opencv-python \
        opencv-python-headless \
        opencv-contrib-python \
        opencv-contrib-python-headless \
    && pip install --no-cache-dir --no-deps --force-reinstall \
        opencv-contrib-python==4.10.0.84 \
    && python -c "import importlib.metadata as m; packages = sorted((d.metadata['Name'].lower(), d.version) for d in m.distributions() if d.metadata['Name'].lower().startswith('opencv-')); assert packages == [('opencv-contrib-python', '4.10.0.84')], packages; import cv2; assert cv2.__version__ == '4.10.0', cv2.__version__"

COPY . .

EXPOSE 8034

CMD ["python", "manage.py", "runserver", "0.0.0.0:8034"]
