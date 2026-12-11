# TrustMatrix AI

TrustMatrix AI analyzes documents, text, images, barcodes, and QR codes and combines observable findings into explainable reports. Findings support human review; they do not prove fraud or authenticity.

## Stack

- Backend: Python, FastAPI, Pydantic, PyMongo.
- Frontend: React, Vite, Tailwind CSS, Recharts.
- Storage: MongoDB (`trustmatrix` only) and confined local files.
- Analysis: Tesseract, OpenCV, Pillow, PyMuPDF, python-docx, pikepdf, pyHanko, scikit-learn.

## Implemented features

- PDF/DOCX extraction, printed Bangla/English OCR, and document forensics.
- Text preprocessing, linguistic features, segments, explainable classification, and model integrity checks.
- Image metadata, ELA, noise, copy-move, and resampling analysis.
- Barcode and offline QR payload analysis.
- Curated knowledge retrieval (lexical BM25), intelligence reports, and rule-based risk assessments.
- Scan history, stored evidence, and unified dashboard.

The installed English text classifier is available. Bangla and mixed-language text features work, but their classifiers are untrained and withhold predictions. Pretrained image-forensics inference and handwriting OCR are unavailable by default. Current knowledge retrieval uses neither an LLM nor vector search.

## Implementation guides

- [Upload workflow](docs/UPLOAD_WORKFLOW.md)
- [OCR workflow](docs/OCR_WORKFLOW.md)
- [Document forensics](docs/DOCUMENT_FORENSICS.md)
- [Text detection](docs/AI_TEXT_DETECTION.md)
- [Model training and validation](docs/AI_MODEL_TRAINING_AND_VALIDATION.md)
- [Knowledge retrieval](docs/KNOWLEDGE_BASE.md)
- [Intelligence reports](docs/INTELLIGENCE_REPORT.md)

Backend tests use the configured database. Run them against a disposable local MongoDB instance named `trustmatrix` with temporary `STORAGE_DIR`, never a shared deployment.

## Project status

Under development; implemented phases are preserved through the unified dashboard. See the implementation guides for supported behavior and limitations.
