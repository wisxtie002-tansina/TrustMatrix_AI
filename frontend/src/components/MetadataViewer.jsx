import { AlertCircle, FileCode, Info } from "lucide-react";

function MetaField({ label, value, mono = false }) {
  const display =
    value === null || value === undefined || value === "" ? "Not recorded" : String(value);
  const isMissing = display === "Not recorded";

  return (
    <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
      <dt className="text-[11px] font-medium text-tm-muted">{label}</dt>
      <dd
        className={`mt-1 text-xs break-words ${
          mono ? "font-mono" : "font-medium"
        } ${isMissing ? "text-tm-muted italic" : "text-tm-text"}`}
      >
        {display}
      </dd>
    </div>
  );
}

export default function MetadataViewer({ metadata }) {
  if (!metadata) {
    return (
      <div className="rounded-xl border border-dashed border-tm-border bg-tm-sidebar p-6 text-center text-xs text-tm-muted">
        No metadata summary available for this run.
      </div>
    );
  }

  const isPdf = metadata.document_format === "pdf";
  const xmpEntries = Object.entries(metadata.xmp_fields || {});
  const disagreements = metadata.metadata_disagreements || [];
  const customProps = metadata.custom_properties || [];
  const ooxmlParts = metadata.ooxml_parts_inspected || [];

  return (
    <div className="space-y-4">
      {metadata.metadata_trust_note && (
        <div className="flex items-start gap-2.5 rounded-xl border border-tm-purple/30 bg-tm-purple/10 p-3.5 text-xs leading-relaxed text-tm-text">
          <Info
            aria-hidden="true"
            className="mt-0.5 h-4 w-4 shrink-0 text-tm-purple-light"
          />
          <p>{metadata.metadata_trust_note}</p>
        </div>
      )}

      {isPdf ? (
        <>
          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <MetaField label="PDF Version" value={metadata.pdf_version} mono />
            <MetaField label="Page Count" value={metadata.page_count} mono />
            <MetaField
              label="Encryption"
              value={
                metadata.is_encrypted
                  ? metadata.encryption_method || "Encrypted"
                  : "Unencrypted"
              }
            />
            <MetaField
              label="Linearized (Fast Web View)"
              value={metadata.is_linearized ? "Yes" : "No"}
            />
            <MetaField label="Title" value={metadata.title} />
            <MetaField label="Author" value={metadata.author} />
            <MetaField label="Creator Tool" value={metadata.creator} />
            <MetaField label="PDF Producer" value={metadata.producer} />
            <MetaField label="Subject" value={metadata.subject} />
            <MetaField label="Keywords" value={metadata.keywords} />
            <MetaField
              label="Creation Date (Raw / UTC)"
              value={metadata.creation_date_utc || metadata.creation_date_raw}
              mono
            />
            <MetaField
              label="Modification Date (Raw / UTC)"
              value={
                metadata.modification_date_utc || metadata.modification_date_raw
              }
              mono
            />
          </dl>

          {metadata.object_structure && (
            <div className="rounded-xl border border-tm-border bg-tm-sidebar p-3.5 text-xs">
              <p className="font-semibold text-tm-text">
                PDF Object Graph Summary
              </p>
              <p className="mt-1 text-tm-muted">
                Total PDF Objects:{" "}
                <span className="font-mono text-tm-text">
                  {metadata.object_structure.total_pdf_objects}
                </span>{" "}
                · Stream Objects:{" "}
                <span className="font-mono text-tm-text">
                  {metadata.object_structure.stream_object_count}
                </span>{" "}
                · XMP Stream Present:{" "}
                <span className="font-mono text-tm-text">
                  {metadata.xmp_present ? "Yes" : "No"}
                </span>
              </p>
              {metadata.trailer_ids && metadata.trailer_ids.length > 0 && (
                <p className="mt-1.5 font-mono text-[11px] text-tm-muted break-all">
                  Trailer /ID: [{metadata.trailer_ids.join(" , ")}]
                </p>
              )}
            </div>
          )}

          {disagreements.length > 0 && (
            <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 text-xs text-amber-200 space-y-1.5">
              <div className="flex items-center gap-2 font-semibold text-amber-100">
                <AlertCircle aria-hidden="true" className="h-4 w-4" />
                <span>Document Info vs. XMP Disagreements</span>
              </div>
              <ul className="list-disc pl-5 space-y-1 font-mono text-[11px]">
                {disagreements.map((d, idx) => (
                  <li key={idx}>{d}</li>
                ))}
              </ul>
            </div>
          )}

          {xmpEntries.length > 0 && (
            <div className="rounded-xl border border-tm-border bg-tm-sidebar p-3.5">
              <div className="mb-2.5 flex items-center gap-2 text-xs font-semibold text-tm-text">
                <FileCode
                  aria-hidden="true"
                  className="h-4 w-4 text-tm-purple-light"
                />
                <span>Extracted XMP Metadata Fields</span>
              </div>
              <dl className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {xmpEntries.map(([k, v]) => (
                  <MetaField key={k} label={`XMP ${k}`} value={v} mono />
                ))}
              </dl>
            </div>
          )}
        </>
      ) : (
        <>
          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <MetaField label="Author (dc:creator)" value={metadata.author} />
            <MetaField
              label="Last Modified By"
              value={metadata.last_modified_by}
            />
            <MetaField
              label="Revision Counter (cp:revision)"
              value={metadata.revision_count}
              mono
            />
            <MetaField label="Application" value={metadata.application} />
            <MetaField label="App Version" value={metadata.app_version} mono />
            <MetaField label="Company" value={metadata.company} />
            <MetaField
              label="Total Editing Minutes"
              value={metadata.total_editing_minutes}
              mono
            />
            <MetaField
              label="Archive Entries"
              value={metadata.archive_entry_count}
              mono
            />
            <MetaField label="Title" value={metadata.title} />
            <MetaField label="Subject" value={metadata.subject} />
            <MetaField
              label="Created (UTC / Raw)"
              value={metadata.created_utc || metadata.created_raw}
              mono
            />
            <MetaField
              label="Modified (UTC / Raw)"
              value={metadata.modified_utc || metadata.modified_raw}
              mono
            />
          </dl>

          {ooxmlParts.length > 0 && (
            <div className="rounded-xl border border-tm-border bg-tm-sidebar p-3.5 text-xs">
              <p className="font-semibold text-tm-text">
                Inspected OOXML Package Parts
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {ooxmlParts.map((part) => (
                  <span
                    key={part}
                    className="rounded-md border border-tm-border bg-tm-elevated px-2 py-0.5 font-mono text-[11px] text-tm-purple-light"
                  >
                    {part}
                  </span>
                ))}
              </div>
            </div>
          )}

          {customProps.length > 0 && (
            <div className="rounded-xl border border-tm-border bg-tm-sidebar p-3.5 text-xs">
              <p className="mb-2 font-semibold text-tm-text">
                Custom OOXML Properties (docProps/custom.xml)
              </p>
              <dl className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {customProps.map((prop, idx) => (
                  <MetaField
                    key={`${prop.name}-${idx}`}
                    label={`${prop.name} (${prop.type})`}
                    value={prop.value}
                    mono
                  />
                ))}
              </dl>
            </div>
          )}
        </>
      )}
    </div>
  );
}
