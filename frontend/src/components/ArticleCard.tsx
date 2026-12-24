"use client";

import { useState } from "react";
import { ArticleSummary, SOURCE_LABELS } from "@/lib/api";

const VERIFICATION_BADGES: Record<string, { label: string; style: string }> = {
  verified_doi: {
    label: "DOI Verificado",
    style: "bg-emerald-50 text-emerald-800 border-emerald-200",
  },
  verified_pmid: {
    label: "PubMed Verificado",
    style: "bg-sky-50 text-sky-800 border-sky-200",
  },
  verified_preprint: {
    label: "Preprint Verificado",
    style: "bg-indigo-50 text-indigo-800 border-indigo-200",
  },
  grounded_web: {
    label: "Web Fundamentada",
    style: "bg-amber-50 text-amber-800 border-amber-200",
  },
};

export function ArticleCard({ article, index }: { article: ArticleSummary; index: number }) {
  const [expanded, setExpanded] = useState(true);
  const [copied, setCopied] = useState(false);

  const badge = VERIFICATION_BADGES[article.verification_status] ?? {
    label: article.verification_status,
    style: "bg-slate-100 text-slate-700 border-slate-200",
  };

  async function handleCopyCitation() {
    try {
      await navigator.clipboard.writeText(article.bibliographic_reference);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // clipboard unavailable
    }
  }

  return (
    <article className="bg-white border border-slate-200 rounded-2xl shadow-sm overflow-hidden transition-shadow hover:shadow-md">
      <div className="p-6 space-y-4">
        {/* Top Metadata Row */}
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-bold text-slate-400">#{index + 1}</span>
          <span className={`px-2.5 py-0.5 rounded-full border font-semibold ${badge.style}`}>
            {badge.label}
          </span>
          <span className="px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-700 font-medium">
            {SOURCE_LABELS[article.source_platform] ?? article.source_platform.toUpperCase()}
          </span>
          {article.published_date && (
            <span className="text-slate-500">Publicado em {article.published_date}</span>
          )}
          {article.journal && (
            <span className="text-slate-600 font-medium">· {article.journal}</span>
          )}
          <span className="ml-auto px-2.5 py-0.5 rounded-full bg-teal-50 text-teal-800 font-semibold border border-teal-200">
            Relevância {article.relevance_score.toFixed(1)}/10
          </span>
        </div>

        {/* Title & Authors */}
        <div>
          <h3 className="text-lg sm:text-xl font-bold text-slate-900 leading-snug">
            <a
              href={article.canonical_url}
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-teal-700 transition-colors"
            >
              {article.title}
            </a>
          </h3>
          {article.authors.length > 0 && (
            <p className="text-sm text-slate-500 mt-1.5">
              {article.authors.slice(0, 6).join(", ")}
              {article.authors.length > 6 ? ` (+${article.authors.length - 6} autores)` : ""}
            </p>
          )}
        </div>

        {/* Executive Summary */}
        <div className="p-4 rounded-xl bg-slate-50 border border-slate-100 text-sm text-slate-700 leading-relaxed">
          <div className="text-xs font-bold uppercase tracking-wider text-teal-800 mb-1">
            Resumo Executivo
          </div>
          {article.executive_summary}
        </div>

        {/* Toggle detailed structured analysis */}
        <div className="flex items-center justify-between pt-1">
          <button
            type="button"
            onClick={() => setExpanded((prev) => !prev)}
            className="text-xs font-semibold text-teal-700 hover:text-teal-900"
          >
            {expanded ? "Ocultar análise detalhada ▲" : "Mostrar análise detalhada ▼"}
          </button>

          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={handleCopyCitation}
              className="text-xs font-medium text-slate-500 hover:text-slate-900"
            >
              {copied ? "Referência copiada ✓" : "Copiar referência"}
            </button>
            <a
              href={article.canonical_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 px-3.5 py-1.5 rounded-lg bg-slate-900 hover:bg-teal-800 text-white text-xs font-semibold transition-colors"
            >
              {article.doi ? `DOI: ${article.doi}` : "Abrir Artigo Original"} ↗
            </a>
          </div>
        </div>

        {expanded && (
          <div className="grid sm:grid-cols-2 gap-4 pt-4 border-t border-slate-100 text-sm">
            <div className="space-y-1">
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                Problema &amp; Lacuna
              </h4>
              <p className="text-slate-700 leading-relaxed">{article.problem_statement}</p>
            </div>

            <div className="space-y-1">
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                Abordagem / Metodologia
              </h4>
              <p className="text-slate-700 leading-relaxed">{article.methodology}</p>
            </div>

            <div className="sm:col-span-2 space-y-1.5">
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                Principais Achados
              </h4>
              <ul className="list-disc pl-5 space-y-1 text-slate-700">
                {article.key_findings.map((finding, i) => (
                  <li key={i} className="leading-relaxed">
                    {finding}
                  </li>
                ))}
              </ul>
            </div>

            <div className="space-y-1">
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                Limitações &amp; Impacto
              </h4>
              <p className="text-slate-700 leading-relaxed">{article.limitations_and_impact}</p>
            </div>

            <div className="space-y-1">
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                Relevância para seu Tópico
              </h4>
              <p className="text-slate-700 leading-relaxed">{article.relevance_to_topic}</p>
            </div>

            <div className="sm:col-span-2 pt-3 border-t border-slate-100">
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-1">
                Referência Bibliográfica
              </h4>
              <p className="text-xs font-mono text-slate-600 bg-slate-50 p-3 rounded-lg border border-slate-200 break-words">
                {article.bibliographic_reference}
              </p>
            </div>
          </div>
        )}
      </div>
    </article>
  );
}
