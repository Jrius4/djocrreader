# Scanline — OCR ID/License Scanner Prototype

Upload a photo or scan of a national ID or driver's license, run it through
PaddleOCR, and get back structured fields (name, ID number, dates, etc.)
with per-field confidence. Prototype scope: no auth, synchronous processing,
local dev only.

- `backend/` — Django + Django REST Framework + PaddleOCR
- `frontend/` — Next.js (App Router) + TypeScript + Tailwind

## Quick start (no Docker)

**Backend**

```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then set DJANGO_SECRET_KEY to a real random value
python manage.py migrate
python manage.py runserver
```

The first OCR request after a fresh install downloads PaddleOCR's model
files (~15MB) to `~/.paddleocr/` — this requires outbound internet access
and takes longer than subsequent requests.

**Frontend**

```bash
cd frontend
npm install
cp .env.local.example .env.local   # or create it with NEXT_PUBLIC_API_BASE_URL
npm run dev
```

Open http://localhost:3000. The backend must be running at
http://localhost:8000 (or whatever `NEXT_PUBLIC_API_BASE_URL` points to).

## Quick start (Docker)

```bash
docker compose up --build
```

Frontend at http://localhost:3000, backend API at http://localhost:8000.
PaddleOCR's downloaded models and uploaded images persist in named volumes
across rebuilds.

## Known install gotchas

- Install `paddlepaddle` (CPU wheel), **not** `paddlepaddle-gpu`, unless you
  have a matching CUDA setup — mixing them up is the most common failure.
- On Python 3.12+, `setuptools` isn't bundled by default and Paddle needs it
  explicitly (`pip install setuptools`, already in `requirements.txt`).
- OpenCV (a PaddleOCR dependency) needs `libgomp1`, `libglib2.0-0`, `libsm6`,
  `libxext6`, `libxrender1` on minimal/slim Linux images — the Dockerfile
  installs these; on bare metal, install them if you hit import errors.
- The `paddlepaddle`/`paddleocr` wheels total several hundred MB — make sure
  you have a few GB of free disk before installing.

## Running backend tests

```bash
cd backend
source venv/bin/activate
python manage.py test scans
```

These test the field-extraction/parsing layer against fixture OCR output —
fast and deterministic, no PaddleOCR model load required.

## Out of scope for this prototype

Auth, cloud deployment, background job queue, editing extracted fields,
auto document-type detection, document types beyond national ID / driver's
license, non-English OCR. See the field-parsing logic in
`backend/scans/ocr/parsers/` if you want to extend it.
