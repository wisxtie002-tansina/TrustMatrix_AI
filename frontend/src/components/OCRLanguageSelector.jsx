import { useId } from "react";
import { Languages } from "lucide-react";

const LANGUAGE_CHOICES = [
  { value: "auto", label: "Auto / Mixed (ben+eng)" },
  { value: "bn", label: "Bangla (বাংলা — ben)" },
  { value: "en", label: "English (eng)" },
];

export default function OCRLanguageSelector({
  language = "auto",
  onChangeLanguage,
  forceOcr = false,
  onChangeForceOcr,
  disabled = false,
  showForceOcr = true,
}) {
  const selectId = useId();
  const forceId = useId();

  return (
    <div className="flex flex-wrap items-center gap-3">
      <div className="flex items-center gap-2">
        <label
          htmlFor={selectId}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-tm-muted"
        >
          <Languages
            aria-hidden="true"
            className="h-3.5 w-3.5 text-tm-purple-light"
          />
          <span>Language:</span>
        </label>
        <select
          id={selectId}
          value={language}
          disabled={disabled}
          onChange={(event) => onChangeLanguage?.(event.target.value)}
          className="rounded-lg border border-tm-border bg-tm-bg px-2.5 py-1.5 text-xs font-medium text-tm-text focus:border-tm-purple focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple/40 disabled:opacity-50"
        >
          {LANGUAGE_CHOICES.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
      </div>

      {showForceOcr && (
        <label
          htmlFor={forceId}
          className={`inline-flex items-center gap-1.5 text-xs text-tm-muted cursor-pointer select-none ${
            disabled ? "opacity-50 pointer-events-none" : ""
          }`}
        >
          <input
            id={forceId}
            type="checkbox"
            checked={forceOcr}
            disabled={disabled}
            onChange={(event) => onChangeForceOcr?.(event.target.checked)}
            className="h-3.5 w-3.5 rounded border-tm-border accent-tm-purple"
          />
          <span>Force OCR on digital pages</span>
        </label>
      )}
    </div>
  );
}
