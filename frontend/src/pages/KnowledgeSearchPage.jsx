import { useCallback, useEffect, useMemo, useState } from "react";
import { BookOpen, Database, FileText, Info, Search } from "lucide-react";
import EmptyState from "../components/EmptyState.jsx";
import ErrorMessage from "../components/ErrorMessage.jsx";
import LoadingState from "../components/LoadingState.jsx";
import PageHeader from "../components/PageHeader.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import { getKnowledgeHealth, searchKnowledge } from "../services/api.js";

const MAX_QUERY_CHARS = 500;

const LANGUAGE_OPTIONS = [
  { value: "", label: "All languages" },
  { value: "bn", label: "Bangla" },
  { value: "en", label: "English" },
  { value: "bn+en", label: "Mixed" },
];

const LANGUAGE_LABELS = {
  bn: "Bangla",
  en: "English",
  "bn+en": "Mixed",
  unknown: "Unknown",
};

const TOP_K_OPTIONS = [3, 5, 10];

const EXAMPLE_QUERIES = [
  "error level analysis JPEG",
  "digital signature incremental update",
  "জাল নথি মেটাডেটা",
];

const CONTROL_CLASS =
  "rounded-lg border border-tm-border bg-tm-sidebar px-3 py-1.5 text-xs text-tm-text focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple";

function escapeRegExp(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Highlight matched lexical terms inside an excerpt without injecting HTML. */
function HighlightedExcerpt({ content, terms }) {
  const parts = useMemo(() => {
    const cleaned = (terms || []).filter(Boolean).sort((a, b) => b.length - a.length);
    if (cleaned.length === 0) return [{ text: content, match: false }];
    const pattern = new RegExp(`(${cleaned.map(escapeRegExp).join("|")})`, "giu");
    return content
      .split(pattern)
      .filter((segment) => segment !== "")
      .map((segment) => ({
        text: segment,
        match: cleaned.some((t) => t.toLocaleLowerCase() === segment.toLocaleLowerCase()),
      }));
  }, [content, terms]);

  return (
    <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-tm-text">
      {parts.map((part, idx) =>
        part.match ? (
          <mark
            key={idx}
            className="rounded bg-tm-purple/25 px-0.5 text-tm-text"
          >
            {part.text}
          </mark>
        ) : (
          <span key={idx}>{part.text}</span>
        )
      )}
    </p>
  );
}

function formatPages(result) {
  if (result.page_start == null) return null;
  return result.page_start === result.page_end
    ? `Page ${result.page_start}`
    : `Pages ${result.page_start}–${result.page_end}`;
}

function ResultCard({ result }) {
  const pages = formatPages(result);
  const relativePct = Math.round((result.relative_score || 0) * 100);

  return (
    <article className="rounded-xl border border-tm-border bg-tm-bg/60 p-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-md border border-tm-purple/40 bg-tm-purple/10 px-2 py-0.5 font-mono text-[11px] text-tm-purple-light">
              #{result.rank}
            </span>
            <h3 className="text-sm font-semibold text-tm-text break-words">
              {result.source?.title || result.source?.filename || "Untitled source"}
            </h3>
          </div>
          <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-tm-muted">
            <span className="inline-flex items-center gap-1">
              <FileText aria-hidden="true" className="h-3.5 w-3.5" />
              {result.source?.filename}
            </span>
            {result.section && <span>· {result.section}</span>}
            {pages && <span>· {pages}</span>}
            <span>· {LANGUAGE_LABELS[result.language] || result.language}</span>
          </p>
        </div>
        <div className="shrink-0 sm:text-right">
          <p className="text-xs text-tm-muted">BM25 score</p>
          <p className="font-mono text-sm text-tm-text">{result.score.toFixed(3)}</p>
          <div
            className="mt-1 h-1.5 w-28 overflow-hidden rounded-full bg-tm-elevated"
            role="img"
            aria-label={`${relativePct}% of the top result's score`}
          >
            <div
              className="h-full rounded-full bg-tm-purple"
              style={{ width: `${relativePct}%` }}
            />
          </div>
        </div>
      </div>

      <div className="mt-3">
        <HighlightedExcerpt content={result.content} terms={result.matched_terms} />
      </div>

      {result.matched_terms?.length > 0 && (
        <p className="mt-3 text-[11px] text-tm-muted">
          Matched terms: {result.matched_terms.join(", ")}
        </p>
      )}

      <details className="mt-3 text-[11px] text-tm-muted">
        <summary className="cursor-pointer select-none hover:text-tm-text">
          Source provenance
        </summary>
        <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2 font-mono">
          <div>
            <dt className="inline text-tm-muted/80">source_id: </dt>
            <dd className="inline break-all">{result.source_id}</dd>
          </div>
          <div>
            <dt className="inline text-tm-muted/80">chunk: </dt>
            <dd className="inline break-all">
              {result.chunk_id} (#{result.chunk_index})
            </dd>
          </div>
          <div>
            <dt className="inline text-tm-muted/80">source sha256: </dt>
            <dd className="inline break-all">{result.source?.sha256}</dd>
          </div>
          <div>
            <dt className="inline text-tm-muted/80">version: </dt>
            <dd className="inline">
              v{result.source?.version}
              {result.source?.ingested_at &&
                ` · ingested ${new Date(result.source.ingested_at).toLocaleString()}`}
            </dd>
          </div>
        </dl>
      </details>
    </article>
  );
}

export default function KnowledgeSearchPage() {
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState(null);
  const [query, setQuery] = useState("");
  const [language, setLanguage] = useState("");
  const [topK, setTopK] = useState(5);
  const [isSearching, setIsSearching] = useState(false);
  const [error, setError] = useState(null);
  const [response, setResponse] = useState(null);

  const loadHealth = useCallback(() => {
    setHealthError(null);
    getKnowledgeHealth()
      .then(setHealth)
      .catch((err) => setHealthError(err.message || "Unable to load knowledge-base status."));
  }, []);

  useEffect(() => {
    loadHealth();
  }, [loadHealth]);

  const runSearch = useCallback(
    async (searchQuery) => {
      const trimmed = (searchQuery || "").trim();
      setError(null);
      if (!trimmed) {
        setError("Enter a Bangla or English search query.");
        return;
      }
      if (trimmed.length > MAX_QUERY_CHARS) {
        setError(`Queries are limited to ${MAX_QUERY_CHARS} characters.`);
        return;
      }
      setIsSearching(true);
      try {
        const res = await searchKnowledge({
          query: trimmed,
          topK,
          language: language || null,
        });
        setResponse(res);
      } catch (err) {
        setResponse(null);
        setError(err.message || "Knowledge search failed.");
      } finally {
        setIsSearching(false);
      }
    },
    [language, topK]
  );

  const handleSubmit = (event) => {
    event.preventDefault();
    if (!isSearching) runSearch(query);
  };

  const handleExample = (example) => {
    setQuery(example);
    runSearch(example);
  };

  const isEmptyCorpus = health && health.chunk_count === 0;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Knowledge Base"
        description="Search curated Bangla and English reference documents. Results are verbatim excerpts with source, section and page citations."
        badge={
          health ? (
            <StatusBadge
              status={isEmptyCorpus ? "planned" : "connected"}
              label={
                isEmptyCorpus
                  ? "Knowledge base empty"
                  : `${health.source_count} sources · ${health.chunk_count} chunks`
              }
            />
          ) : (
            <StatusBadge status="checking" label="Checking knowledge base" />
          )
        }
      />

      <ErrorMessage
        title="Knowledge-base status unavailable"
        message={healthError}
        onRetry={loadHealth}
      />

      <div className="flex items-start gap-2.5 rounded-xl border border-tm-border bg-tm-card p-4 text-xs leading-relaxed text-tm-muted">
        <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-tm-purple-light" />
        <p>
          This is <span className="font-semibold text-tm-text">keyword (BM25 lexical) retrieval</span>,
          not semantic or vector search: results must share words with your query. Scores rank
          relevance within one search and are not probabilities. Excerpts describe reference
          material, not findings about any scanned item.
        </p>
      </div>

      <SectionCard title="Search" subtitle="Bangla, English and mixed-language queries are supported.">
        <form onSubmit={handleSubmit} className="space-y-3">
          <label htmlFor="knowledge-query" className="sr-only">
            Search query
          </label>
          <div className="flex flex-col gap-2 sm:flex-row">
            <div className="relative flex-1">
              <Search
                aria-hidden="true"
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-tm-muted"
              />
              <input
                id="knowledge-query"
                type="search"
                value={query}
                maxLength={MAX_QUERY_CHARS}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="e.g. error level analysis  ·  জাল নথি মেটাডেটা"
                className="w-full rounded-lg border border-tm-border bg-tm-sidebar py-2 pl-9 pr-3 text-sm text-tm-text placeholder:text-tm-muted/70 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
              />
            </div>
            <button
              type="submit"
              disabled={isSearching}
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-tm-purple px-4 py-2 text-xs font-medium text-white transition hover:bg-tm-purple/90 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple-light"
            >
              <Search aria-hidden="true" className="h-4 w-4" />
              <span>{isSearching ? "Searching..." : "Search"}</span>
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-xs text-tm-muted">
            <label className="inline-flex items-center gap-2">
              Language
              <select
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                className={CONTROL_CLASS}
              >
                {LANGUAGE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="inline-flex items-center gap-2">
              Results
              <select
                value={topK}
                onChange={(e) => setTopK(Number(e.target.value))}
                className={CONTROL_CLASS}
              >
                {TOP_K_OPTIONS.map((k) => (
                  <option key={k} value={k}>
                    Top {k}
                  </option>
                ))}
              </select>
            </label>
            <span className="inline-flex flex-wrap items-center gap-1.5">
              Try:
              {EXAMPLE_QUERIES.map((example) => (
                <button
                  key={example}
                  type="button"
                  onClick={() => handleExample(example)}
                  disabled={isSearching}
                  className="rounded-md border border-tm-border bg-tm-elevated px-2 py-0.5 text-[11px] text-tm-text transition hover:border-tm-purple/50 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
                >
                  {example}
                </button>
              ))}
            </span>
          </div>
        </form>
      </SectionCard>

      <ErrorMessage title="Search failed" message={error} onRetry={query.trim() ? () => runSearch(query) : undefined} />

      {isSearching && <LoadingState message="Searching the knowledge base..." />}

      {!isSearching && isEmptyCorpus && !response && (
        <EmptyState
          icon={Database}
          title="No knowledge sources ingested yet"
          description="Place trusted PDF, DOCX, TXT or Markdown references in backend/data/knowledge/sources/ and run the ingestion CLI (backend/scripts/ingest_knowledge.py). There is no upload endpoint by design."
        />
      )}

      {!isSearching && response && (
        <SectionCard
          title="Results"
          subtitle={`${response.result_count} excerpt${response.result_count === 1 ? "" : "s"} for “${response.query}” · ${response.retrieval_method}`}
        >
          {response.result_count === 0 ? (
            <EmptyState icon={BookOpen} title="No matching excerpts" description={response.notice} />
          ) : (
            <div className="space-y-3">
              {response.results.map((result) => (
                <ResultCard key={result.chunk_id} result={result} />
              ))}
            </div>
          )}
        </SectionCard>
      )}
    </div>
  );
}
