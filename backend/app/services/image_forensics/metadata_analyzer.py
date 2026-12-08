"""Read-only EXIF, XMP, PNG text chunk, thumbnail, and privacy-safe GPS inspection."""

from datetime import datetime, timezone
from io import BytesIO
import re
from typing import Any

from lxml import etree
from PIL import ExifTags, Image

from app.services.image_forensics.evidence_builder import build_image_evidence

ORIENTATION_LABELS: dict[int, str] = {
    1: "Horizontal (normal)",
    2: "Mirror horizontal",
    3: "Rotate 180",
    4: "Mirror vertical",
    5: "Mirror horizontal & rotate 270 CW",
    6: "Rotate 90 CW",
    7: "Mirror horizontal & rotate 90 CW",
    8: "Rotate 270 CW",
}

EDITING_SOFTWARE_TOKENS: tuple[str, ...] = (
    "photoshop",
    "gimp",
    "lightroom",
    "snapseed",
    "canva",
    "illustrator",
    "affinity",
    "corel",
    "paint.net",
    "pixelmator",
    "pillow",
    "opencv",
    "imagemagick",
    "acdsee",
    "fotor",
    "picsart",
)

AI_GENERATOR_TOKENS: tuple[str, ...] = (
    "midjourney",
    "dall-e",
    "dalle",
    "stable diffusion",
    "automatic1111",
    "comfyui",
    "invokeai",
    "firefly",
    "imagen",
    "trainedalgorithmicmedia",
    "ai generated",
    "bing image creator",
    "leonardo",
    "flux",
)

EXIF_IFD_OFFSET = 0x8769
GPS_IFD_OFFSET = 0x8825
EXIF_DATETIME_RE = re.compile(r"^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})")
PNG_SENSITIVE_TEXT_KEYS = frozenset({"parameters", "prompt", "negative prompt", "workflow", "comment", "description"})


def _safe_str(value: Any, limit: int = 240) -> str | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="replace")
    else:
        text = str(value)
    cleaned = "".join(ch for ch in text if ch >= " " or ch in "\t").strip()
    if not cleaned:
        return None
    return cleaned[:limit]


def _format_rational(value: Any) -> str | None:
    if value is None:
        return None
    try:
        if hasattr(value, "numerator") and hasattr(value, "denominator"):
            if value.denominator == 0:
                return None
            if abs(float(value)) < 1.0 and value.numerator == 1:
                return f"1/{value.denominator}"
            return f"{float(value):.4g}"
        if isinstance(value, tuple) and len(value) == 2 and value[1]:
            return f"{value[0] / value[1]:.4g}"
        return _safe_str(value, 64)
    except Exception:
        return None


def _parse_exif_datetime(raw: str | None) -> tuple[datetime | None, bool]:
    """Parse standard EXIF `YYYY:MM:DD HH:MM:SS` timestamps; returns `(dt_or_none, malformed_flag)`."""
    if not raw:
        return None, False
    cleaned = raw.strip()
    match = EXIF_DATETIME_RE.match(cleaned)
    if match:
        y, m, d, hh, mm, ss = (int(x) for x in match.groups())
        try:
            return datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc), False
        except ValueError:
            return None, True
    try:
        iso = cleaned.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(iso)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed, False
    except ValueError:
        return None, True


def _extract_xmp_safe(pil_img: Image.Image) -> dict[str, Any]:
    """Parse XMP packet safely using non-resolving XML parser (`resolve_entities=False`)."""
    raw_xmp: bytes | str | None = pil_img.info.get("xmp") or pil_img.info.get("XML:com.adobe.xmp")
    if raw_xmp is None:
        return {}
    if isinstance(raw_xmp, str):
        raw_bytes = raw_xmp.encode("utf-8", errors="ignore")
    else:
        raw_bytes = bytes(raw_xmp)

    start = raw_bytes.find(b"<x:xmpmeta")
    if start == -1:
        start = raw_bytes.find(b"<rdf:RDF")
    if start == -1:
        return {}

    end_tag = b"</x:xmpmeta>" if b"</x:xmpmeta>" in raw_bytes else b"</rdf:RDF>"
    end = raw_bytes.find(end_tag, start)
    xml_slice = raw_bytes[start : end + len(end_tag)] if end != -1 else raw_bytes[start : start + 65536]

    out: dict[str, Any] = {}
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
        root = etree.fromstring(xml_slice, parser=parser)
        interesting = {
            "CreatorTool": "creator_tool",
            "CreateDate": "xmp_create_date",
            "ModifyDate": "xmp_modify_date",
            "Software": "xmp_software",
            "DigitalSourceType": "digital_source_type",
        }
        software_agents: list[str] = []
        for elem in root.iter():
            local = etree.QName(elem).localname if isinstance(elem.tag, str) else ""
            if local in interesting and elem.text and elem.text.strip():
                out[interesting[local]] = _safe_str(elem.text, 180)
            if local == "softwareAgent" and elem.text and elem.text.strip():
                agent = _safe_str(elem.text, 100)
                if agent and agent not in software_agents:
                    software_agents.append(agent)
            for attr_k, attr_v in elem.attrib.items():
                attr_local = etree.QName(attr_k).localname if "}" in attr_k else attr_k
                if attr_local in interesting and attr_v.strip():
                    out.setdefault(interesting[attr_local], _safe_str(attr_v, 180))
                if attr_local == "softwareAgent" and attr_v.strip():
                    agent = _safe_str(attr_v, 100)
                    if agent and agent not in software_agents:
                        software_agents.append(agent)
        if software_agents:
            out["history_software_agents"] = software_agents[:8]
    except Exception:
        out["xmp_parse_warning"] = "Embedded XMP packet could not be parsed cleanly."
    return out


def _extract_exif_thumbnail_dimensions(pil_img: Image.Image) -> tuple[int, int] | None:
    """Safely inspect embedded EXIF IFD1 JPEG thumbnail dimensions if present in APP1."""
    if pil_img.format != "JPEG":
        return None
    try:
        exif = pil_img.getexif()
        ifd1 = exif.get_ifd(0x01)
        if not ifd1:
            return None
        # IFD1 may declare width/length (tags 256/257) or JPEGInterchangeFormat (513/514)
        raw_bytes = getattr(pil_img.fp, "getvalue", lambda: None)() if hasattr(pil_img, "fp") else None
        if raw_bytes:
            offset = ifd1.get(513)
            length = ifd1.get(514)
            if isinstance(offset, int) and isinstance(length, int) and length > 100:
                exif_blob = pil_img.info.get("exif")
                if isinstance(exif_blob, bytes) and exif_blob.startswith(b"Exif\x00\x00"):
                    tiff = exif_blob[6:]
                    thumb_bytes = tiff[offset : offset + length]
                    if thumb_bytes.startswith(b"\xff\xd8"):
                        with Image.open(BytesIO(thumb_bytes)) as timg:
                            return timg.size
        tw = ifd1.get(256)
        th = ifd1.get(257)
        if isinstance(tw, int) and isinstance(th, int) and tw > 0 and th > 0:
            return (tw, th)
    except Exception:
        return None
    return None


def analyze_image_metadata(
    *,
    raw_bytes: bytes,
    scan_id: str,
    run_id: str,
) -> dict[str, Any]:
    """Inspect image container metadata, EXIF, XMP, timestamps, software, and redacted GPS."""
    evidence: list[dict[str, Any]] = []

    with Image.open(BytesIO(raw_bytes)) as img:
        detected_format = str(img.format or "UNKNOWN").upper()
        width, height = img.size
        mode = str(img.mode)
        has_icc_profile = bool(img.info.get("icc_profile"))
        has_alpha = "A" in mode or ("transparency" in img.info)
        is_animated = bool(getattr(img, "is_animated", False))

        exif = img.getexif()
        exif_named: dict[str, Any] = {}
        for tag_id, val in exif.items():
            name = ExifTags.TAGS.get(tag_id, f"Tag_{tag_id}")
            exif_named[name] = val

        sub_exif: dict[str, Any] = {}
        try:
            ifd_exif = exif.get_ifd(EXIF_IFD_OFFSET)
            for tag_id, val in ifd_exif.items():
                name = ExifTags.TAGS.get(tag_id, f"Tag_{tag_id}")
                sub_exif[name] = val
        except Exception:
            pass

        gps_ifd: dict[Any, Any] = {}
        try:
            gps_ifd = dict(exif.get_ifd(GPS_IFD_OFFSET) or {})
        except Exception:
            gps_ifd = {}
        # Never expose raw lat/lon coordinates; only check presence of coordinate/GPS keys
        gps_present = bool(gps_ifd) or any(
            k for k in exif_named if str(k).lower().startswith("gps")
        )

        xmp_fields = _extract_xmp_safe(img)
        thumb_size = _extract_exif_thumbnail_dimensions(img)

        png_text_keys: list[str] = []
        png_text_values: dict[str, str] = {}
        for k, v in img.info.items():
            if k in {"icc_profile", "exif", "xmp", "XML:com.adobe.xmp", "dpi", "transparency"}:
                continue
            key_str = str(k)
            val_str = _safe_str(v, 220)
            if val_str:
                png_text_keys.append(key_str)
                if key_str.lower() in {"software", "creator", "source", "author", "creation time"} or any(
                    tok in val_str.lower() for tok in (*EDITING_SOFTWARE_TOKENS, *AI_GENERATOR_TOKENS)
                ):
                    png_text_values[key_str] = val_str

    make = _safe_str(exif_named.get("Make"), 120)
    model = _safe_str(exif_named.get("Model"), 120)
    software = _safe_str(exif_named.get("Software"), 160)
    orientation_raw = exif_named.get("Orientation")
    orientation = int(orientation_raw) if isinstance(orientation_raw, int) else None
    orientation_label = (
        ORIENTATION_LABELS.get(orientation, f"Non-standard ({orientation})")
        if orientation is not None
        else None
    )

    dt_original = _safe_str(sub_exif.get("DateTimeOriginal") or exif_named.get("DateTimeOriginal"), 64)
    dt_digitized = _safe_str(sub_exif.get("DateTimeDigitized") or exif_named.get("DateTimeDigitized"), 64)
    dt_file = _safe_str(exif_named.get("DateTime"), 64)

    exposure_time = _format_rational(sub_exif.get("ExposureTime"))
    f_number = _format_rational(sub_exif.get("FNumber"))
    iso_raw = sub_exif.get("ISOSpeedRatings") or sub_exif.get("PhotographicSensitivity")
    iso_speed = int(iso_raw[0]) if isinstance(iso_raw, tuple) and iso_raw else (
        int(iso_raw) if isinstance(iso_raw, int) else None
    )
    focal_length = _format_rational(sub_exif.get("FocalLength"))

    total_exif_tags = len(exif_named) + len(sub_exif)
    exif_present = total_exif_tags > 0

    gps_note = (
        "GPS metadata tags were present in EXIF and redacted to protect precise location privacy."
        if gps_present
        else "No GPS location tags detected in EXIF."
    )

    # 1. Informational summary of container + EXIF fields
    cam_desc = " ".join(part for part in (make, model) if part) or "Not recorded"
    evidence.append(
        build_image_evidence(
            scan_id=scan_id,
            run_id=run_id,
            category="metadata",
            severity="info",
            title="Image container and EXIF metadata inventory",
            description=(
                f"Inspected {detected_format} image ({width}×{height}px, mode {mode}) with "
                f"{total_exif_tags} EXIF tag(s)."
            ),
            observed_value=(
                f"Format={detected_format}, Dimensions={width}x{height}, Camera={cam_desc}, "
                f"Software={software or 'Not recorded'}, Orientation={orientation_label or 'Not recorded'}, "
                f"GPS={'Present (redacted)' if gps_present else 'Absent'}"
            ),
            expected_context=(
                "Original camera JPEG captures normally include Make, Model, and DateTimeOriginal; "
                "PNG files and social-media/messaging exports routinely omit EXIF headers."
            ),
            reasoning=(
                "Metadata establishes provenance hints (capture hardware, software encoder, timestamps) "
                "without inferring authenticity from field presence alone."
            ),
            limitations=(
                "EXIF and XMP fields are plain metadata headers that can be edited, stripped, or preserved across re-saves."
            ),
            content_location="Image container header / EXIF IFD0+ExifIFD",
        )
    )

    if gps_present:
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="info",
                title="GPS location metadata detected and redacted",
                description="EXIF GPSInfo block is present; coordinates were stripped from reports for privacy.",
                observed_value=f"GPS IFD tags present ({len(gps_ifd)} tag(s)); values redacted",
                expected_context="Smartphones often embed GPS tags unless disabled or scrubbed during platform upload.",
                reasoning="TrustMatrix records GPS presence while withholding precise geographic coordinates.",
                limitations="GPS tags do not verify capture location because coordinates can be altered or retained across copies.",
                content_location="EXIF GPSInfo IFD (0x8825)",
            )
        )

    # 2. Missing EXIF notice (conservative severity)
    if not exif_present:
        missing_sev = "low" if detected_format == "JPEG" else "info"
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity=missing_sev,
                title="EXIF camera metadata absent",
                description=(
                    f"No EXIF camera/capture tags were found in this {detected_format} file."
                ),
                observed_value="exif_tag_count = 0",
                expected_context=(
                    "Direct smartphone/DSLR JPEGs normally retain EXIF blocks, whereas web exports, "
                    "WhatsApp/messaging forwards, screenshots, and PNG files frequently strip EXIF."
                ),
                reasoning=(
                    "Missing EXIF prevents verifying capture device or original camera timestamp, "
                    "increasing reliance on pixel-level signal checks."
                ),
                limitations=(
                    "Absence of EXIF is very common on harmless social-media downloads, screenshots, and privacy-scrubbed images."
                ),
                content_location="EXIF APP1",
            )
        )

    # 3. Editing software / AI generator string detection across Software, XMP, and PNG text
    software_candidates = [
        ("EXIF Software", software),
        ("XMP CreatorTool", xmp_fields.get("creator_tool")),
        ("XMP Software", xmp_fields.get("xmp_software")),
        ("XMP DigitalSourceType", xmp_fields.get("digital_source_type")),
        *[
            (f"XMP History ({idx + 1})", agent)
            for idx, agent in enumerate(xmp_fields.get("history_software_agents") or [])
        ],
        *[(f"PNG {k}", v) for k, v in png_text_values.items()],
    ]
    matched_ai: list[str] = []
    matched_editors: list[str] = []
    for label, text_val in software_candidates:
        if not text_val:
            continue
        low = text_val.lower()
        if any(tok in low for tok in AI_GENERATOR_TOKENS):
            matched_ai.append(f"{label}: {text_val}")
        elif any(tok in low for tok in EDITING_SOFTWARE_TOKENS):
            matched_editors.append(f"{label}: {text_val}")

    if matched_ai:
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="medium",
                title="AI image-generation metadata marker detected",
                description="Explicit generative-AI tool or IPTC algorithmic media markers appear in metadata.",
                observed_value="; ".join(matched_ai[:3]),
                expected_context="Authentic optical camera photographs do not write generative model strings.",
                reasoning="Embedded software/text metadata identifies an image generation pipeline or synthetic export tool.",
                limitations="AI tool strings identify workflow origin metadata; lack of such tags does not prove camera capture.",
                content_location="Software / XMP / PNG metadata chunks",
            )
        )
    elif matched_editors:
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="low",
                title="Image editing or re-encoding software signature detected",
                description="Metadata records post-capture processing or image-manipulation software.",
                observed_value="; ".join(matched_editors[:3]),
                expected_context="Unedited camera captures record device firmware rather than desktop/mobile editors.",
                reasoning="Indicates the file passed through editing or programmatic imaging software after capture.",
                limitations="Editing tools are routinely used for benign resizing, cropping, redaction, or color balancing.",
                content_location="EXIF Software / XMP / PNG chunks",
            )
        )

    # 4. Timestamp consistency checks
    parsed_orig, bad_orig = _parse_exif_datetime(dt_original)
    parsed_dig, bad_dig = _parse_exif_datetime(dt_digitized)
    parsed_file, bad_file = _parse_exif_datetime(dt_file)
    parsed_xmp_create, _ = _parse_exif_datetime(xmp_fields.get("xmp_create_date"))

    now_utc = datetime.now(timezone.utc)
    if bad_orig or bad_dig or bad_file:
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="medium",
                title="Malformed EXIF timestamp string",
                description="One or more EXIF date tags do not conform to valid calendar timestamps.",
                observed_value=(
                    f"DateTimeOriginal={dt_original or '—'}, DateTimeDigitized={dt_digitized or '—'}, "
                    f"DateTime={dt_file or '—'}"
                ),
                expected_context="Valid camera timestamps follow `YYYY:MM:DD HH:MM:SS`.",
                reasoning="Malformed dates can occur from buggy tools or manual hex/EXIF tampering.",
                limitations="Non-standard camera firmware clocks can occasionally emit unusual date formats.",
                content_location="EXIF DateTime tags",
            )
        )
    elif parsed_orig and parsed_file and (parsed_file - parsed_orig).total_seconds() < -60:
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="medium",
                title="File modification timestamp precedes capture timestamp",
                description="EXIF DateTime is earlier than DateTimeOriginal.",
                observed_value=f"DateTimeOriginal={dt_original} vs DateTime={dt_file}",
                expected_context="File DateTime is normally equal to or later than DateTimeOriginal.",
                reasoning="Chronological inversion suggests partial metadata editing or clock manipulation.",
                limitations="Timezone shifts or manual camera clock resets between capture and software save can create small offsets.",
                content_location="EXIF DateTime / DateTimeOriginal",
            )
        )
    elif any(
        dt and dt.year > now_utc.year + 1
        for dt in (parsed_orig, parsed_dig, parsed_file)
    ):
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="medium",
                title="Future timestamp recorded in EXIF",
                description="Image EXIF metadata contains a calendar year beyond the current year.",
                observed_value=f"DateTimeOriginal={dt_original or '—'}, DateTime={dt_file or '—'}",
                expected_context="Timestamps should not exceed current real-world time.",
                reasoning="Future dates indicate an improperly set device clock or back/forward-dated metadata.",
                limitations="Misconfigured camera date settings can produce future timestamps without tampering.",
                content_location="EXIF DateTime tags",
            )
        )
    elif parsed_orig and parsed_xmp_create and abs((parsed_orig - parsed_xmp_create).total_seconds()) > 86400:
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="low",
                title="EXIF vs XMP creation timestamp mismatch",
                description="EXIF DateTimeOriginal and XMP CreateDate differ by more than 24 hours.",
                observed_value=f"EXIF={dt_original} vs XMP={xmp_fields.get('xmp_create_date')}",
                expected_context="Camera capture dates preserved into XMP should normally agree.",
                reasoning="Disagreement suggests metadata regeneration during editing or container conversion.",
                limitations="Export pipelines often initialize XMP CreateDate to export time rather than capture time.",
                content_location="EXIF vs XMP packet",
            )
        )

    # 5. Embedded EXIF thumbnail aspect mismatch
    if thumb_size and thumb_size[0] > 0 and thumb_size[1] > 0 and height > 0 and width > 0:
        main_ratio = width / height
        thumb_ratio = thumb_size[0] / thumb_size[1]
        # Account for 90/270 EXIF orientation rotation before comparing aspect ratios
        if orientation in {5, 6, 7, 8}:
            thumb_ratio_oriented = thumb_size[1] / thumb_size[0]
            rel_diff = min(
                abs(main_ratio - thumb_ratio) / max(main_ratio, 1e-6),
                abs(main_ratio - thumb_ratio_oriented) / max(main_ratio, 1e-6),
            )
        else:
            rel_diff = abs(main_ratio - thumb_ratio) / max(main_ratio, 1e-6)

        if rel_diff > 0.15:
            evidence.append(
                build_image_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="metadata",
                    severity="medium",
                    title="Embedded EXIF thumbnail aspect ratio diverges from main image",
                    description=(
                        "Embedded IFD1 EXIF thumbnail has materially different proportions than the primary image."
                    ),
                    observed_value=(
                        f"Main={width}×{height} (ratio {main_ratio:.2f}) vs "
                        f"Thumbnail={thumb_size[0]}×{thumb_size[1]}"
                    ),
                    expected_context="Unmodified camera JPEGs share matching aspect ratios between main image and thumbnail.",
                    reasoning="A cropped or edited JPEG saved by software that left IFD1 stale keeps the old thumbnail dimensions.",
                    limitations="Some mobile sharing apps crop or rotate images while copying original EXIF thumbnails verbatim.",
                    content_location="EXIF IFD1 thumbnail",
                )
            )

    summary = {
        "status": "completed",
        "detected_format": detected_format,
        "width": width,
        "height": height,
        "megapixels": round((width * height) / 1_000_000.0, 2),
        "mode": mode,
        "has_icc_profile": has_icc_profile,
        "has_alpha": has_alpha,
        "is_animated": is_animated,
        "exif_present": exif_present,
        "exif_tag_count": total_exif_tags,
        "make": make,
        "model": model,
        "software": software,
        "orientation": orientation,
        "orientation_label": orientation_label,
        "datetime_original": dt_original,
        "datetime_digitized": dt_digitized,
        "datetime_file": dt_file,
        "camera_settings": {
            "exposure_time": exposure_time,
            "f_number": f_number,
            "iso": iso_speed,
            "focal_length_mm": focal_length,
        },
        "gps_present": gps_present,
        "gps_redacted": gps_present,
        "gps_note": gps_note,
        "xmp_fields": xmp_fields,
        "png_text_keys": png_text_keys,
        "thumbnail_dimensions": list(thumb_size) if thumb_size else None,
        "editing_software_detected": bool(matched_editors),
        "ai_metadata_markers_detected": bool(matched_ai),
    }
    return {"summary": summary, "evidence": evidence}
