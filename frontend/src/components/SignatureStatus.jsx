import {
  CheckCircle2,
  FileSignature,
  HelpCircle,
  Info,
  ShieldCheck,
  XCircle,
} from "lucide-react";

const STATUS_BADGE_MAP = {
  certificate_chain_trusted: {
    cls: "border-emerald-500/40 bg-emerald-500/15 text-emerald-200",
    Icon: ShieldCheck,
  },
  cryptographic_integrity_verified: {
    cls: "border-sky-500/40 bg-sky-500/15 text-sky-200",
    Icon: CheckCircle2,
  },
  signature_field_detected: {
    cls: "border-amber-500/40 bg-amber-500/15 text-amber-200",
    Icon: FileSignature,
  },
  signature_verification_unavailable: {
    cls: "border-tm-border bg-tm-elevated text-tm-muted",
    Icon: HelpCircle,
  },
  signature_invalid: {
    cls: "border-rose-500/40 bg-rose-500/15 text-rose-200",
    Icon: XCircle,
  },
};

export default function SignatureStatus({ signatureSummary }) {
  if (!signatureSummary) {
    return (
      <div className="rounded-xl border border-dashed border-tm-border bg-tm-sidebar p-6 text-center text-xs text-tm-muted">
        No digital signature summary available for this run.
      </div>
    );
  }

  const signatures = signatureSummary.signatures || [];

  return (
    <div className="space-y-4">
      {signatureSummary.signature_interpretation_note && (
        <div className="flex items-start gap-2.5 rounded-xl border border-tm-purple/30 bg-tm-purple/10 p-3.5 text-xs leading-relaxed text-tm-text">
          <Info
            aria-hidden="true"
            className="mt-0.5 h-4 w-4 shrink-0 text-tm-purple-light"
          />
          <p>{signatureSummary.signature_interpretation_note}</p>
        </div>
      )}

      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
          <dt className="text-tm-muted">Signature Fields</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-tm-text">
            {signatureSummary.signature_field_count ?? 0}
          </dd>
        </div>
        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
          <dt className="text-tm-muted">Cryptographically Signed</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-tm-text">
            {signatureSummary.signed_field_count ?? 0}
          </dd>
        </div>
        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
          <dt className="text-tm-muted">Unsigned Placeholders</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-tm-text">
            {signatureSummary.unsigned_field_count ?? 0}
          </dd>
        </div>
        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
          <dt className="text-tm-muted">pyHanko Verifier</dt>
          <dd className="mt-1 font-medium text-tm-text">
            {signatureSummary.supported === false
              ? "N/A (DOCX)"
              : signatureSummary.pyhanko_available
              ? "Active (Offline)"
              : "Unavailable"}
          </dd>
        </div>
      </dl>

      {signatures.length === 0 ? (
        <div className="rounded-xl border border-dashed border-tm-border bg-tm-sidebar p-6 text-center text-xs text-tm-muted">
          No digital signature fields (/FT /Sig) were found in this document.
        </div>
      ) : (
        <div className="space-y-3">
          {signatures.map((sig, idx) => {
            const style =
              STATUS_BADGE_MAP[sig.status_code] ||
              STATUS_BADGE_MAP.signature_verification_unavailable;
            const BadgeIcon = style.Icon;

            return (
              <div
                key={`${sig.field_name}-${idx}`}
                className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-tm-border pb-2.5">
                  <div>
                    <p className="font-mono text-sm font-semibold text-tm-text">
                      {sig.field_name}
                    </p>
                    {sig.page_number && (
                      <p className="text-[11px] text-tm-muted">
                        Page {sig.page_number}
                        {sig.bbox
                          ? ` · Widget bbox (${sig.bbox.x0}, ${sig.bbox.y0}, ${sig.bbox.x1}, ${sig.bbox.y1})`
                          : ""}
                      </p>
                    )}
                  </div>

                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${style.cls}`}
                  >
                    <BadgeIcon aria-hidden="true" className="h-3.5 w-3.5" />
                    <span>{sig.status_label}</span>
                  </span>
                </div>

                <p className="leading-relaxed text-tm-text">{sig.explanation}</p>

                <dl className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                  <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                    <dt className="text-[11px] text-tm-muted">Signer Subject</dt>
                    <dd className="mt-0.5 font-mono text-tm-text break-words">
                      {sig.signer_subject || "Not present"}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                    <dt className="text-[11px] text-tm-muted">
                      Certificate Issuer
                    </dt>
                    <dd className="mt-0.5 font-mono text-tm-text break-words">
                      {sig.certificate_issuer || "Not present"}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                    <dt className="text-[11px] text-tm-muted">Signing Time</dt>
                    <dd className="mt-0.5 font-mono text-tm-text break-words">
                      {sig.signing_time || "Not recorded"}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                    <dt className="text-[11px] text-tm-muted">
                      Full-File Byte Coverage
                    </dt>
                    <dd className="mt-0.5 font-mono text-tm-text">
                      {sig.is_signed
                        ? sig.covers_entire_file
                          ? "Yes (Entire file covered)"
                          : `No (${sig.post_signature_bytes} trailing bytes)`
                        : "Unsigned field"}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                    <dt className="text-[11px] text-tm-muted">SubFilter</dt>
                    <dd className="mt-0.5 font-mono text-tm-text break-all">
                      {sig.subfilter || "—"}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                    <dt className="text-[11px] text-tm-muted">
                      Reason / Location
                    </dt>
                    <dd className="mt-0.5 text-tm-text break-words">
                      {[sig.reason, sig.location].filter(Boolean).join(" · ") ||
                        "—"}
                    </dd>
                  </div>
                </dl>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
