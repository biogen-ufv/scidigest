"use client";

import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { DAY_OPTIONS, DigestPageData, fetchDigestPage } from "@/lib/api";
import { ArticleCard } from "@/components/ArticleCard";

export function DigestViewer({ accessToken }: { accessToken: string }) {
  const searchParams = useSearchParams();
  const initialWeek = searchParams.get("week") || "";

  const [selectedWeek, setSelectedWeek] = useState(initialWeek);
  const [sourceFilter, setSourceFilter] = useState("");
  const [verificationFilter, setVerificationFilter] = useState("");
  const [searchText, setSearchText] = useState("");

  const [data, setData] = useState<DigestPageData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const payload = await fetchDigestPage(accessToken, {
        week: selectedWeek || undefined,
        source: sourceFilter || undefined,
        verification: verificationFilter || undefined,
        q: searchText.trim() || undefined,
      });
      setData(payload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the digest.");
    } finally {
      setLoading(false);
    }
  }, [accessToken, selectedWeek, sourceFilter, verificationFilter, searchText]);

  useEffect(() => {
    const timer = setTimeout(() => {
      void loadData();
    }, 150);
    return () => clearTimeout(timer);
  }, [loadData]);

  if (error) {
    return (
      <div className="max-w-4xl mx-auto px-4 py-16">
        <div className="bg-red-50 border border-red-200 rounded-2xl p-6 text-red-800">
          <h2 className="font-bold text-lg">Could not open this digest page</h2>
          <p className="text-sm mt-1">{error}</p>
        </div>
      </div>
    );
  }

  if (loading && !data) {
    return (
      <div className="max-w-5xl mx-auto px-4 py-16 text-center text-slate-500 text-sm">
        Loading scientific curation...
      </div>
    );
  }

  if (!data) return null;

  const { subscription, available_weeks, selected_digest, total_sent_articles } = data;
  const dayLabel = DAY_OPTIONS.find((d) => d.value === subscription.day_of_week)?.label ?? "";

  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 py-8 space-y-6">
      {/* Masthead */}
      <section className="rounded-2xl bg-gradient-to-br from-slate-900 via-slate-900 to-teal-900 text-white p-6 sm:p-8 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="text-xs font-semibold uppercase tracking-widest text-teal-300">
            Weekly Scientific Digest
          </span>
          <span
            className={`px-3 py-1 rounded-full text-xs font-semibold ${
              subscription.is_active
                ? "bg-teal-500/20 text-teal-200 border border-teal-400/30"
                : "bg-amber-500/20 text-amber-200 border border-amber-400/30"
            }`}
          >
            {subscription.is_active ? "Active" : "Paused"} · Every {dayLabel} at{" "}
            {subscription.preferred_time} ({subscription.timezone})
          </span>
        </div>

        <h1 className="text-2xl sm:text-3xl font-bold mt-3 leading-tight">{subscription.topic}</h1>

        <div className="flex flex-wrap items-center gap-2 mt-4">
          {subscription.keywords.map((kw) => (
            <span
              key={kw}
              className="px-2.5 py-1 rounded-lg bg-white/10 text-slate-100 text-xs font-medium"
            >
              #{kw}
            </span>
          ))}
          <span className="ml-auto text-xs text-slate-300">
            {available_weeks.length} issue(s) · {total_sent_articles} unique article(s) curated
          </span>
        </div>
      </section>

      {/* Filters & Week Selector */}
      <section className="bg-white border border-slate-200 rounded-2xl p-4 sm:p-5 flex flex-col lg:flex-row gap-3 items-stretch lg:items-center">
        <div className="flex-1 min-w-[200px]">
          <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1">
            Issue / Week
          </label>
          <select
            value={selectedWeek || selected_digest?.week_key || ""}
            onChange={(e) => setSelectedWeek(e.target.value)}
            className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-600"
          >
            {available_weeks.length === 0 && <option value="">No issue generated yet</option>}
            {available_weeks.map((wk) => (
              <option key={wk.id} value={wk.week_key}>
                {wk.week_key} ({wk.article_count} articles){wk.is_manual ? " · Manual" : ""}
              </option>
            ))}
          </select>
        </div>

        <div className="w-full lg:w-44">
          <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1">
            Platform
          </label>
          <select
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value)}
            className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-600"
          >
            <option value="">All sources</option>
            <option value="openalex">OpenAlex</option>
            <option value="semantic_scholar">Semantic Scholar</option>
            <option value="europepmc">Europe PMC</option>
            <option value="pubmed">PubMed</option>
            <option value="scielo">SciELO</option>
            <option value="arxiv">arXiv</option>
          </select>
        </div>

        <div className="w-full lg:w-48">
          <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1">
            Verification
          </label>
          <select
            value={verificationFilter}
            onChange={(e) => setVerificationFilter(e.target.value)}
            className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-600"
          >
            <option value="">All badges</option>
            <option value="verified_doi">Verified DOI</option>
            <option value="verified_pmid">Verified PubMed</option>
            <option value="verified_preprint">Verified Preprint</option>
            <option value="grounded_web">Grounded Web</option>
          </select>
        </div>

        <div className="flex-1 min-w-[200px]">
          <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1">
            Filter this issue
          </label>
          <input
            type="search"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder="Search title, journal or term..."
            className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600"
          />
        </div>
      </section>

      {/* Main Content */}
      {!selected_digest ? (
        <div className="bg-white border border-dashed border-slate-300 rounded-2xl p-10 text-center space-y-2">
          <h2 className="text-lg font-bold text-slate-800">Waiting for the first weekly issue</h2>
          <p className="text-sm text-slate-500 max-w-lg mx-auto">
            As soon as the scheduler runs the curation (or when you start a manual run from the management link), the verified articles and their summaries will appear here.
          </p>
        </div>
      ) : (
        <div className="space-y-6">
          {/* Weekly Executive Overview */}
          <section className="bg-teal-50/70 border border-teal-200 rounded-2xl p-6 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold uppercase tracking-wider text-teal-900">
                Overview of Issue {selected_digest.week_key}
              </h2>
              <span className="text-xs text-teal-800">
                E-mail status: <strong>{selected_digest.email_status}</strong>
              </span>
            </div>
            <p className="text-sm sm:text-base text-slate-800 leading-relaxed">
              {selected_digest.executive_overview}
            </p>
          </section>

          {/* Articles List */}
          {selected_digest.articles.length === 0 ? (
            <div className="bg-white border border-slate-200 rounded-2xl p-8 text-center text-sm text-slate-500">
              No article in this issue matches the filters.
            </div>
          ) : (
            <div className="space-y-5">
              {selected_digest.articles.map((article, idx) => (
                <ArticleCard key={article.id} article={article} index={idx} />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
