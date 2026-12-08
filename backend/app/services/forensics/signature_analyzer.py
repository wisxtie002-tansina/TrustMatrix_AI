"""Digital signature field detection and offline cryptographic verification via pyHanko."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import certifi
import pikepdf
import pymupdf

from app.services.forensics.evidence_builder import build_evidence

try:
    from asn1crypto import pem as asn1_pem
    from asn1crypto import x509 as asn1_x509
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.diff_analysis import ModificationLevel
    from pyhanko.sign.validation import SignatureCoverageLevel, validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    PYHANKO_AVAILABLE = True
except Exception:  # pragma: no cover - defensive fallback
    PYHANKO_AVAILABLE = False

STATE_FIELD_DETECTED = "signature_field_detected"
STATE_CRYPTO_VERIFIED = "cryptographic_integrity_verified"
STATE_CHAIN_TRUSTED = "certificate_chain_trusted"
STATE_VERIFICATION_UNAVAILABLE = "signature_verification_unavailable"
STATE_SIGNATURE_INVALID = "signature_invalid"

STATE_LABELS = {
    STATE_FIELD_DETECTED: "Signature field detected",
    STATE_CRYPTO_VERIFIED: "Cryptographic integrity verified",
    STATE_CHAIN_TRUSTED: "Certificate chain trusted",
    STATE_VERIFICATION_UNAVAILABLE: "Signature verification unavailable",
    STATE_SIGNATURE_INVALID: "Signature invalid",
}


@lru_cache(maxsize=1)
def _load_local_trust_roots() -> list:
    """Load local CA bundle certificates from certifi for offline trust-chain evaluation."""
    if not PYHANKO_AVAILABLE:
        return []
    roots = []
    try:
        pem_bytes = Path(certifi.where()).read_bytes()
        for _type_name, _headers, der_bytes in asn1_pem.unarmor(pem_bytes, multiple=True):
            roots.append(asn1_x509.Certificate.load(der_bytes))
    except Exception:
        return []
    return roots


def _run_pyhanko_validation(embedded_sig) -> object:
    """Execute `validate_pdf_signature` safely even if an asyncio loop is active on the caller thread."""
    vc = ValidationContext(
        trust_roots=_load_local_trust_roots() or None,
        allow_fetching=False,
    )

    def _invoke():
        return validate_pdf_signature(
            embedded_sig,
            signer_validation_context=vc,
        )

    try:
        asyncio.get_running_loop()
        in_running_loop = True
    except RuntimeError:
        in_running_loop = False

    if in_running_loop:
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(_invoke).result(timeout=15)
    return _invoke()


def _collect_widget_locations(doc: pymupdf.Document) -> dict[str, dict]:
    """Map signature field name -> `{page_number, bbox}` from PyMuPDF widgets."""
    locations: dict[str, dict] = {}
    for page_idx in range(doc.page_count):
        page = doc[page_idx]
        try:
            for widget in page.widgets() or []:
                ftype = str(widget.field_type_string or "").lower()
                if ftype == "signature":
                    fname = str(widget.field_name or f"Signature_{page_idx + 1}")
                    rect = widget.rect
                    locations[fname] = {
                        "page_number": page_idx + 1,
                        "bbox": {
                            "x0": round(float(rect.x0), 2),
                            "y0": round(float(rect.y0), 2),
                            "x1": round(float(rect.x1), 2),
                            "y1": round(float(rect.y1), 2),
                        },
                    }
        except Exception:
            continue
    return locations


def _collect_pikepdf_sig_fields(pk_pdf: pikepdf.Pdf) -> list[dict]:
    """Walk `/AcroForm /Fields` in pikepdf to locate `/FT /Sig` dictionaries (signed or unsigned)."""
    found: list[dict] = []

    def _walk(fields_array, prefix: str = "") -> None:
        for item in fields_array:
            if not isinstance(item, pikepdf.Dictionary):
                continue
            t_val = str(item.get("/T") or "").strip()
            full_name = f"{prefix}.{t_val}".strip(".") if t_val else (prefix or "UnnamedSigField")
            ft = str(item.get("/FT") or "")
            kids = item.get("/Kids")

            if ft == "/Sig" or "/V" in item and isinstance(item.get("/V"), pikepdf.Dictionary) and str(item["/V"].get("/Type", "")) == "/Sig":
                v_obj = item.get("/V") if isinstance(item.get("/V"), pikepdf.Dictionary) else None
                byte_range: list[int] = []
                subfilter = None
                reason = None
                location_str = None
                signer_name = None
                signing_time_raw = None

                if v_obj is not None:
                    if "/ByteRange" in v_obj:
                        try:
                            byte_range = [int(x) for x in v_obj["/ByteRange"]]
                        except Exception:
                            byte_range = []
                    if "/SubFilter" in v_obj:
                        subfilter = str(v_obj["/SubFilter"])
                    if "/Reason" in v_obj:
                        reason = str(v_obj["/Reason"])
                    if "/Location" in v_obj:
                        location_str = str(v_obj["/Location"])
                    if "/Name" in v_obj:
                        signer_name = str(v_obj["/Name"])
                    if "/M" in v_obj:
                        signing_time_raw = str(v_obj["/M"])

                found.append(
                    {
                        "field_name": full_name,
                        "is_signed": v_obj is not None and "/Contents" in v_obj,
                        "byte_range": byte_range,
                        "subfilter": subfilter,
                        "reason": reason,
                        "location_meta": location_str,
                        "signer_name": signer_name,
                        "signing_time_raw": signing_time_raw,
                    }
                )
            elif kids and isinstance(kids, pikepdf.Array):
                _walk(kids, full_name)

    try:
        acro = pk_pdf.Root.get("/AcroForm")
        if isinstance(acro, pikepdf.Dictionary) and "/Fields" in acro:
            _walk(acro["/Fields"])
    except Exception:
        pass

    return found


def analyze_pdf_signatures(
    raw_pdf_bytes: bytes,
    doc: pymupdf.Document,
    pk_pdf: pikepdf.Pdf,
    *,
    scan_id: str,
    run_id: str,
) -> tuple[dict, list[dict]]:
    """Detect PDF signature fields and perform offline cryptographic verification via pyHanko."""
    evidence: list[dict] = []
    file_len = len(raw_pdf_bytes)

    widget_locs = _collect_widget_locations(doc)
    pk_fields = _collect_pikepdf_sig_fields(pk_pdf)

    # Ensure widgets not listed under AcroForm /Fields are also captured
    known_names = {f["field_name"] for f in pk_fields}
    for w_name in widget_locs:
        if w_name not in known_names:
            pk_fields.append(
                {
                    "field_name": w_name,
                    "is_signed": False,
                    "byte_range": [],
                    "subfilter": None,
                    "reason": None,
                    "location_meta": None,
                    "signer_name": None,
                    "signing_time_raw": None,
                }
            )

    pyhanko_by_name: dict[str, object] = {}
    if PYHANKO_AVAILABLE and any(f["is_signed"] for f in pk_fields):
        try:
            reader = PdfFileReader(BytesIO(raw_pdf_bytes), strict=False)
            for emb_sig in reader.embedded_signatures:
                fname = str(emb_sig.field_name or "UnnamedSigField")
                pyhanko_by_name[fname] = emb_sig
        except Exception:
            pyhanko_by_name = {}

    signatures_report: list[dict] = []

    for field_info in pk_fields:
        fname = field_info["field_name"]
        loc_meta = widget_locs.get(fname, {})
        page_num = loc_meta.get("page_number")
        bbox = loc_meta.get("bbox")
        byte_range = field_info["byte_range"]

        covers_entire_file = False
        post_sig_bytes = 0
        if len(byte_range) == 4:
            signed_end = byte_range[2] + byte_range[3]
            covers_entire_file = byte_range[0] == 0 and signed_end == file_len
            post_sig_bytes = max(0, file_len - signed_end)

        cert_subject = field_info["signer_name"]
        cert_issuer = None
        cert_serial = None
        signing_time = field_info["signing_time_raw"]
        mod_level_str = None
        coverage_str = None

        if not field_info["is_signed"]:
            status_code = STATE_FIELD_DETECTED
            explanation = (
                "An unsigned digital signature placeholder field (/FT /Sig) is present, "
                "but no cryptographic signature value (/V /Contents) has been applied."
            )
            sev = "info"
        elif not PYHANKO_AVAILABLE:
            status_code = STATE_VERIFICATION_UNAVAILABLE
            explanation = (
                "A signed PDF signature dictionary was detected, but pyHanko cryptographic "
                "verification is unavailable in the runtime environment."
            )
            sev = "low"
        else:
            emb_sig = pyhanko_by_name.get(fname)
            if emb_sig is None and len(pyhanko_by_name) == 1 and len(pk_fields) == 1:
                emb_sig = next(iter(pyhanko_by_name.values()))

            if emb_sig is None:
                status_code = STATE_VERIFICATION_UNAVAILABLE
                explanation = (
                    "Signature dictionary contains /Contents, but the CMS container could not be "
                    "parsed as a standard PKCS#7 / CAdES PDF signature."
                )
                sev = "medium"
            else:
                try:
                    if emb_sig.signer_cert is not None:
                        cert_subject = emb_sig.signer_cert.subject.human_friendly
                        cert_issuer = emb_sig.signer_cert.issuer.human_friendly
                        cert_serial = hex(int(emb_sig.signer_cert.serial_number))
                except Exception:
                    pass

                try:
                    val_status = _run_pyhanko_validation(emb_sig)
                    intact = bool(getattr(val_status, "intact", False))
                    valid = bool(getattr(val_status, "valid", False))
                    trusted = bool(getattr(val_status, "trusted", False))
                    coverage_obj = getattr(val_status, "coverage", None)
                    mod_level_obj = getattr(val_status, "modification_level", None)
                    coverage_str = getattr(coverage_obj, "name", str(coverage_obj)) if coverage_obj else None
                    mod_level_str = getattr(mod_level_obj, "name", str(mod_level_obj)) if mod_level_obj else None
                    signer_reported_dt = getattr(val_status, "signer_reported_dt", None)
                    if signer_reported_dt is not None:
                        signing_time = signer_reported_dt.isoformat()

                    disallowed_post_mod = (
                        mod_level_obj == ModificationLevel.OTHER
                        or coverage_obj == SignatureCoverageLevel.UNCLEAR
                    )

                    if not intact or not valid or disallowed_post_mod:
                        status_code = STATE_SIGNATURE_INVALID
                        sev = "high"
                        if not intact or not valid:
                            explanation = (
                                "Cryptographic verification FAILED: the signed byte range digest or "
                                "CMS signature does not match the embedded certificate public key."
                            )
                        else:
                            explanation = (
                                "The cryptographic signature over an earlier byte range was followed by "
                                "disallowed incremental modifications to document content."
                            )
                    elif trusted:
                        status_code = STATE_CHAIN_TRUSTED
                        sev = "info"
                        explanation = (
                            "Cryptographic digest is intact and the signing certificate chains to a "
                            "trusted root CA in the local trust store."
                        )
                    else:
                        status_code = STATE_CRYPTO_VERIFIED
                        sev = "low" if post_sig_bytes == 0 else "medium"
                        explanation = (
                            "Cryptographic integrity over the signed byte range is mathematically verified "
                            "(signed bytes have not been altered), but the signer certificate chain is "
                            "self-signed or not anchored in the local CA bundle."
                        )
                except Exception as exc:
                    status_code = STATE_VERIFICATION_UNAVAILABLE
                    sev = "medium"
                    explanation = (
                        f"Cryptographic validation could not complete ({type(exc).__name__})."
                    )

        sig_record = {
            "field_name": fname,
            "is_signed": field_info["is_signed"],
            "status_code": status_code,
            "status_label": STATE_LABELS[status_code],
            "page_number": page_num,
            "bbox": bbox,
            "signer_subject": cert_subject,
            "certificate_issuer": cert_issuer,
            "certificate_serial": cert_serial,
            "signing_time": signing_time,
            "reason": field_info["reason"],
            "location": field_info["location_meta"],
            "subfilter": field_info["subfilter"],
            "byte_range": byte_range,
            "covers_entire_file": covers_entire_file,
            "post_signature_bytes": post_sig_bytes,
            "coverage_level": coverage_str,
            "modification_level": mod_level_str,
            "explanation": explanation,
        }
        signatures_report.append(sig_record)

        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="signature",
                severity=sev,
                title=f"Digital signature field '{fname}': {STATE_LABELS[status_code]}",
                description=explanation,
                observed_value=(
                    f"status={status_code} | signer='{cert_subject or 'none'}' | "
                    f"covers_entire_file={covers_entire_file} | post_sig_bytes={post_sig_bytes}"
                ),
                expected_context=(
                    "Validly signed PDFs maintain intact cryptographic digests across the signed byte "
                    "range without unauthorized post-signature modifications."
                ),
                page_number=page_num,
                location=bbox,
                reasoning=(
                    "Digital signatures bind a specific byte range to a key pair, enabling detection of "
                    "any byte modification after signing."
                ),
                limitations=(
                    "Anyone can generate a self-signed certificate and sign a modified PDF; cryptographic "
                    "integrity alone proves only that bytes were unchanged since signing, NOT that the signer "
                    "identity is genuine unless the certificate chain is trusted and verified."
                ),
            )
        )

    summary = {
        "supported": True,
        "pyhanko_available": PYHANKO_AVAILABLE,
        "signature_field_count": len(signatures_report),
        "signed_field_count": sum(1 for s in signatures_report if s["is_signed"]),
        "unsigned_field_count": sum(1 for s in signatures_report if not s["is_signed"]),
        "has_invalid_signature": any(
            s["status_code"] == STATE_SIGNATURE_INVALID for s in signatures_report
        ),
        "has_trusted_signature": any(
            s["status_code"] == STATE_CHAIN_TRUSTED for s in signatures_report
        ),
        "has_verified_integrity": any(
            s["status_code"] in {STATE_CRYPTO_VERIFIED, STATE_CHAIN_TRUSTED}
            for s in signatures_report
        ),
        "signatures": signatures_report,
        "signature_interpretation_note": (
            "The absence of a digital signature is normal for most PDFs and is never proof of forgery. "
            "Conversely, the presence of a signature proves authenticity only when both cryptographic "
            "integrity and the signer's trusted certificate authority chain are verified."
        ),
    }
    return summary, evidence
