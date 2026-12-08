import { Languages } from "lucide-react";

const LANGUAGE_DISPLAY = {
  bangla: "Bangla (বাংলা)",
  english: "English",
  mixed: "Mixed (Bangla + English)",
  unknown: "Unknown / Unrecognized",
};

export default function LanguageDistribution({ language, distribution, overview }) {
  if (!distribution) {
    return null;
  }

  const banglaPct = Number(distribution.bangla ?? 0);
  const englishPct = Number(distribution.english ?? 0);

  return (
    <div className="rounded-xl border border-tm-border bg-tm-bg/70 p-4 space-y-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Languages aria-hidden="true" className="h-4 w-4 text-tm-purple-light" />
          <h4 className="text-xs font-semibold text-tm-text">
            Detected Script &amp; Language Distribution
          </h4>
        </div>
        <span className="rounded-full border border-tm-purple/40 bg-tm-purple/15 px-2.5 py-0.5 text-xs font-medium text-tm-purple-light">
          {LANGUAGE_DISPLAY[language] || language || "Unknown"}
        </span>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <label htmlFor="tm-lang-dist-bn" className="font-medium text-tm-text">
              Bangla Script (U+0980–U+09FF)
            </label>
            <span className="font-mono text-tm-purple-light tabular-nums">
              {banglaPct}%
              {overview?.bangla_word_count !== undefined
                ? ` (${overview.bangla_word_count.toLocaleString()} words)`
                : ""}
            </span>
          </div>
          <progress
            id="tm-lang-dist-bn"
            className="tm-progress-bar"
            max={100}
            value={banglaPct}
          />
        </div>

        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <label htmlFor="tm-lang-dist-en" className="font-medium text-tm-text">
              English Latin Script (A–Z, a–z)
            </label>
            <span className="font-mono text-tm-purple-light tabular-nums">
              {englishPct}%
              {overview?.english_word_count !== undefined
                ? ` (${overview.english_word_count.toLocaleString()} words)`
                : ""}
            </span>
          </div>
          <progress
            id="tm-lang-dist-en"
            className="tm-progress-bar"
            max={100}
            value={englishPct}
          />
        </div>
      </div>

      <p className="text-[11px] text-tm-muted">
        Percentages measure alphabetical Unicode script distribution between Bangla
        and English letters (excluding numerals and punctuation), not language-model
        classification accuracy.
      </p>
    </div>
  );
}
