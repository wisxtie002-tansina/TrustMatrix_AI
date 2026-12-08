import { Camera, Clock, FileCode, Lock, ShieldAlert } from "lucide-react";

function MetaCell({ label, value, mono = false }) {
  const display =
    value === null || value === undefined || value === ""
      ? "Not recorded"
      : String(value);
  const missing = display === "Not recorded";

  return (
    <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
      <dt className="text-[11px] font-medium text-tm-muted">{label}</dt>
      <dd
        className={`mt-1 text-xs break-words ${
          mono ? "font-mono" : "font-medium"
        } ${missing ? "text-tm-muted italic" : "text-tm-text"}`}
      >
        {display}
      </dd>
    </div>
  );
}

export default function ImageMetadataViewer({ metadata }) {
  if (!metadata) {
    return (
      <div className="rounded-xl border border-dashed border-tm-border bg-tm-sidebar p-6 text-center text-xs text-tm-muted">
        No image metadata summary available for this run.
      </div>
    );
  }

  const cam = metadata.camera_settings || {};
  const xmpEntries = Object.entries(metadata.xmp_fields || {});

  return (
    <div className="space-y-4">
      {/* Privacy-first GPS Banner */}
      <div
        className={`flex items-start gap-2.5 rounded-xl border p-3.5 text-xs leading-relaxed ${
          metadata.gps_present
            ? "border-amber-500/35 bg-amber-500/10 text-amber-100"
            : "border-tm-purple/30 bg-tm-purple/10 text-tm-text"
        }`}
      >
        <Lock
          aria-hidden="true"
          className={`mt-0.5 h-4 w-4 shrink-0 ${
            metadata.gps_present ? "text-amber-300" : "text-tm-purple-light"
          }`}
        />
        <div>
          <p className="font-semibold">
            {metadata.gps_present
              ? "GPS Location Tags Detected (Coordinates Redacted)"
              : "No GPS Coordinates Embedded"}
          </p>
          <p className="mt-0.5 text-tm-muted">{metadata.gps_note}</p>
        </div>
      </div>

      {(metadata.ai_metadata_markers_detected ||
        metadata.editing_software_detected) && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 text-xs text-amber-100">
          <ShieldAlert
            aria-hidden="true"
            className="mt-0.5 h-4 w-4 shrink-0 text-amber-300"
          />
          <p>
            {metadata.ai_metadata_markers_detected
              ? "Generative AI workflow or algorithmic media markers were found in image metadata headers."
              : "Post-capture imaging or conversion software signatures were detected in metadata headers. Benign cropping or format export can write the same fields."}
          </p>
        </div>
      )}

      {/* Primary Container & Camera Metadata */}
      <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
        <div className="flex items-center gap-2 text-xs font-semibold text-tm-text">
          <Camera aria-hidden="true" className="h-4 w-4 text-tm-purple-light" />
          <span>Container Properties, Camera Hardware &amp; Software</span>
        </div>

        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <MetaCell label="Format & Mode" value={`${metadata.detected_format} (${metadata.mode})`} mono />
          <MetaCell
            label="Dimensions"
            value={`${metadata.width} × ${metadata.height} px (${metadata.megapixels} MP)`}
            mono
          />
          <MetaCell label="EXIF Tags Present" value={metadata.exif_present ? `${metadata.exif_tag_count} tags` : "None (0 tags)"} mono />
          <MetaCell label="ICC Color Profile" value={metadata.has_icc_profile ? "Embedded" : "Absent"} />
          <MetaCell label="Camera Make" value={metadata.make} />
          <MetaCell label="Camera Model" value={metadata.model} />
          <MetaCell label="Software / Encoder" value={metadata.software} />
          <MetaCell label="EXIF Orientation" value={metadata.orientation_label} />
        </dl>

        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4 border-t border-tm-border pt-3">
          <MetaCell label="Exposure Time" value={cam.exposure_time} mono />
          <MetaCell label="Aperture (F-Number)" value={cam.f_number ? `f/${cam.f_number}` : null} mono />
          <MetaCell label="ISO Speed" value={cam.iso} mono />
          <MetaCell
            label="Focal Length"
            value={cam.focal_length_mm ? `${cam.focal_length_mm} mm` : null}
            mono
          />
        </dl>
      </div>

      {/* Timestamps & Thumbnail */}
      <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
        <div className="flex items-center gap-2 text-xs font-semibold text-tm-text">
          <Clock aria-hidden="true" className="h-4 w-4 text-tm-purple-light" />
          <span>Capture &amp; Modification Timestamps</span>
        </div>

        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <MetaCell label="DateTimeOriginal (Capture)" value={metadata.datetime_original} mono />
          <MetaCell label="DateTimeDigitized" value={metadata.datetime_digitized} mono />
          <MetaCell label="EXIF DateTime (File/Save)" value={metadata.datetime_file} mono />
          <MetaCell
            label="IFD1 Embedded Thumbnail"
            value={
              metadata.thumbnail_dimensions
                ? `${metadata.thumbnail_dimensions[0]} × ${metadata.thumbnail_dimensions[1]} px`
                : "Not present"
            }
            mono
          />
        </dl>
      </div>

      {xmpEntries.length > 0 && (
        <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-tm-text">
            <FileCode aria-hidden="true" className="h-4 w-4 text-tm-purple-light" />
            <span>Embedded XMP Packet Fields</span>
          </div>
          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {xmpEntries.map(([k, v]) => (
              <MetaCell
                key={k}
                label={k}
                value={Array.isArray(v) ? v.join(", ") : v}
                mono
              />
            ))}
          </dl>
        </div>
      )}

      {metadata.png_text_keys && metadata.png_text_keys.length > 0 && (
        <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 text-xs space-y-2">
          <p className="font-semibold text-tm-text">PNG Text Chunk Keys Inspected</p>
          <div className="flex flex-wrap gap-1.5">
            {metadata.png_text_keys.map((k) => (
              <span
                key={k}
                className="rounded-md border border-tm-border bg-tm-elevated px-2 py-0.5 font-mono text-[11px] text-tm-purple-light"
              >
                {k}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
