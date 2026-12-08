function MetricTile({ label, value, hint }) {
  return (
    <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
      <dt className="text-[11px] text-tm-muted">{label}</dt>
      <dd className="mt-1 font-mono text-xs font-semibold text-tm-text tabular-nums">
        {value}
      </dd>
      {hint && <p className="mt-0.5 text-[10px] text-tm-muted">{hint}</p>}
    </div>
  );
}

export default function LinguisticFeatures({ features }) {
  if (!features) {
    return (
      <div className="rounded-xl border border-dashed border-tm-border bg-tm-sidebar p-6 text-center text-xs text-tm-muted">
        Linguistic feature metrics are not available for this run.
      </div>
    );
  }

  const overview = features.overview || {};
  const sent = features.sentence_structure || {};
  const vocab = features.vocabulary || {};
  const rep = features.repetition || {};
  const stylo = features.stylometry || {};
  const stat = features.statistical || {};
  const buckets = sent.sentence_length_distribution || {};
  const openings = stylo.sentence_openings || {};
  const ngrams = stylo.ngram_profile || {};

  return (
    <div className="space-y-4 text-xs">
      {/* Overview & Sentence Structure */}
      <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
        <div>
          <h4 className="font-semibold text-tm-text">
            A. Sentence &amp; Paragraph Structure
          </h4>
          <p className="text-[11px] text-tm-muted">
            Measured across {overview.word_count ?? 0} lexical words,{" "}
            {sent.sentence_count ?? 0} sentences, and{" "}
            {sent.paragraph_count ?? 0} paragraphs
          </p>
        </div>

        <dl className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
          <MetricTile
            label="Avg Sentence Length"
            value={`${Number(sent.avg_sentence_length ?? 0).toFixed(1)} words`}
            hint={`Median: ${Number(sent.median_sentence_length ?? 0).toFixed(1)}`}
          />
          <MetricTile
            label="Sentence Length Range"
            value={`${sent.min_sentence_length ?? 0} – ${
              sent.max_sentence_length ?? 0
            } words`}
            hint={`Std: ${Number(sent.sentence_length_std ?? 0).toFixed(2)}`}
          />
          <MetricTile
            label="Sentence Length CV"
            value={Number(sent.sentence_length_cv ?? 0).toFixed(3)}
            hint={`Variance: ${Number(sent.sentence_length_variance ?? 0).toFixed(1)}`}
          />
          <MetricTile
            label="Complexity Index"
            value={Number(sent.sentence_complexity_index ?? 0).toFixed(3)}
            hint={`Clauses/sent: ${Number(sent.clauses_per_sentence ?? 0).toFixed(2)}`}
          />
          <MetricTile
            label="Paragraph Length CV"
            value={Number(sent.paragraph_length_cv ?? 0).toFixed(3)}
            hint={`Avg: ${Number(sent.avg_paragraph_length ?? 0).toFixed(1)} words`}
          />
        </dl>

        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 pt-1">
          {[
            ["Short (1–8 words)", buckets.short_1_8 ?? 0],
            ["Medium (9–18 words)", buckets.medium_9_18 ?? 0],
            ["Long (19–30 words)", buckets.long_19_30 ?? 0],
            ["Very Long (31+ words)", buckets.very_long_31_plus ?? 0],
          ].map(([label, count]) => (
            <div
              key={label}
              className="flex items-center justify-between rounded-lg border border-tm-border bg-tm-bg/40 px-2.5 py-1.5"
            >
              <span className="text-[11px] text-tm-muted">{label}</span>
              <span className="font-mono font-semibold text-tm-purple-light">
                {count}
              </span>
            </div>
          ))}
        </div>
      </div>

      {/* Vocabulary Diversity */}
      <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
        <div>
          <h4 className="font-semibold text-tm-text">
            B. Vocabulary &amp; Lexical Diversity
          </h4>
          <p className="text-[11px] text-tm-muted">
            Lexical richness, Moving-Average TTR (25-word window), and rare word
            concentration
          </p>
        </div>

        <dl className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
          <MetricTile
            label="Unique / Total Words"
            value={`${vocab.unique_word_count ?? 0} / ${vocab.word_count ?? 0}`}
            hint={`Avg length: ${Number(vocab.avg_word_length_chars ?? 0).toFixed(2)} chars`}
          />
          <MetricTile
            label="Type-Token Ratio (TTR)"
            value={Number(vocab.type_token_ratio ?? 0).toFixed(3)}
            hint={`Root TTR: ${Number(vocab.root_type_token_ratio ?? 0).toFixed(2)}`}
          />
          <MetricTile
            label="25-Word MATTR"
            value={Number(vocab.lexical_diversity_mattr ?? 0).toFixed(3)}
            hint="Length-adjusted diversity"
          />
          <MetricTile
            label="Rare Words (Once)"
            value={`${(Number(vocab.rare_word_frequency ?? 0) * 100).toFixed(1)}%`}
            hint={`${vocab.hapax_legomena_count ?? 0} hapax words`}
          />
          <MetricTile
            label="Vocabulary Entropy"
            value={Number(vocab.word_frequency_entropy ?? 0).toFixed(3)}
            hint="Normalized [0, 1]"
          />
        </dl>

        {vocab.top_frequent_words && vocab.top_frequent_words.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 pt-1">
            <span className="text-[11px] text-tm-muted mr-1">
              Most frequent words:
            </span>
            {vocab.top_frequent_words.slice(0, 8).map((item) => (
              <span
                key={item.word}
                className="rounded-md border border-tm-border bg-tm-bg/70 px-2 py-0.5 font-mono text-[11px] text-tm-text"
              >
                {item.word} ({item.count}×)
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Repetition Analysis */}
      <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
        <div>
          <h4 className="font-semibold text-tm-text">
            C. Phrase, Structural &amp; Paragraph Repetition
          </h4>
          <p className="text-[11px] text-tm-muted">
            Duplicate multi-word n-grams, repeated sentence scaffolding, and
            cross-paragraph lexical similarity
          </p>
        </div>

        <dl className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
          <MetricTile
            label="Duplicate Bigrams"
            value={`${(Number(rep.duplicate_bigram_ratio ?? 0) * 100).toFixed(1)}%`}
            hint="2-word phrase reuse"
          />
          <MetricTile
            label="Duplicate Trigrams"
            value={`${(Number(rep.duplicate_trigram_ratio ?? 0) * 100).toFixed(1)}%`}
            hint={`4-grams: ${(Number(rep.duplicate_fourgram_ratio ?? 0) * 100).toFixed(1)}%`}
          />
          <MetricTile
            label="Content Word Reuse"
            value={`${(
              Number(rep.content_word_repetition_ratio ?? 0) * 100
            ).toFixed(1)}%`}
            hint="Excludes function words"
          />
          <MetricTile
            label="Repeated Structures"
            value={`${(Number(rep.repeated_structure_ratio ?? 0) * 100).toFixed(1)}%`}
            hint={`Exact dup sentences: ${rep.duplicate_sentence_count ?? 0}`}
          />
          <MetricTile
            label="Max Paragraph Overlap"
            value={`${(Number(rep.max_paragraph_similarity ?? 0) * 100).toFixed(1)}%`}
            hint={`Mean Jaccard: ${(
              Number(rep.mean_paragraph_similarity ?? 0) * 100
            ).toFixed(1)}%`}
          />
        </dl>

        {rep.repeated_phrases && rep.repeated_phrases.length > 0 && (
          <div className="space-y-1.5 pt-1">
            <p className="text-[11px] font-medium text-tm-muted">
              Detected Repeated Multi-Word Phrases:
            </p>
            <div className="flex flex-wrap gap-1.5">
              {rep.repeated_phrases.map((p, idx) => (
                <span
                  key={`${p.phrase}-${idx}`}
                  className="rounded-md border border-amber-500/35 bg-amber-500/10 px-2.5 py-0.5 text-[11px] text-amber-200"
                >
                  “{p.phrase}” ({p.count}×)
                </span>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Stylometric & Statistical Consistency */}
      <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
        <div>
          <h4 className="font-semibold text-tm-text">
            D. Stylometric &amp; Statistical Signals
          </h4>
          <p className="text-[11px] text-tm-muted">
            Burstiness, writing consistency, punctuation profile, function words,
            and subword character n-grams
          </p>
        </div>

        <dl className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
          <MetricTile
            label="Burstiness Score"
            value={Number(stat.burstiness_score ?? 0).toFixed(3)}
            hint="Range [-1.0, +1.0]"
          />
          <MetricTile
            label="Writing Consistency"
            value={Number(stat.writing_consistency_score ?? 0).toFixed(3)}
            hint="Cross-paragraph stability"
          />
          <MetricTile
            label="Function Word Ratio"
            value={`${(Number(stylo.function_word_ratio ?? 0) * 100).toFixed(1)}%`}
            hint={`${stylo.function_word_count ?? 0} tokens`}
          />
          <MetricTile
            label="Punctuation Density"
            value={Number(stylo.punctuation_density ?? 0).toFixed(3)}
            hint="Marks per lexical word"
          />
          <MetricTile
            label="Repeated Openings"
            value={`${(
              Number(openings.repeated_opening_ratio ?? 0) * 100
            ).toFixed(1)}%`}
            hint={`Transitions: ${(
              Number(openings.transition_starter_ratio ?? 0) * 100
            ).toFixed(1)}%`}
          />
          <MetricTile
            label="Char 3-gram Entropy"
            value={Number(ngrams.char_trigram_entropy ?? 0).toFixed(3)}
            hint={`${ngrams.unique_char_trigrams ?? 0} unique 3-grams`}
          />
        </dl>
      </div>
    </div>
  );
}
