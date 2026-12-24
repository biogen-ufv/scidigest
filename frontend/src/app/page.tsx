import { HealthBanner } from "@/components/HealthBanner";
import { SubscriptionForm } from "@/components/SubscriptionForm";

export default function HomePage() {
  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 py-10 space-y-10">
      {/* Hero */}
      <section className="space-y-4">
        <HealthBanner />
        <div className="max-w-3xl space-y-3">
          <h1 className="text-3xl sm:text-4xl font-extrabold text-slate-900 tracking-tight leading-tight">
            Weekly Scientific Curation{" "}
            <span className="text-teal-700">with no hallucinated references</span>
          </h1>
          <p className="text-base text-slate-600 leading-relaxed">
            Combine real academic search (OpenAlex, Semantic Scholar, Europe PMC, PubMed, SciELO, arXiv and DOI validation through Crossref) with structured synthesis by the Gemini API. Every week, at your local time, receive only articles you have not seen before, with a dedicated page and a permanent history.
          </p>
        </div>

        {/* Feature Pillars */}
        <div className="grid sm:grid-cols-3 gap-4 pt-2">
          <div className="bg-white border border-slate-200 rounded-xl p-4">
            <div className="text-xs font-bold uppercase tracking-wider text-teal-700">
              1. Verified Metadata
            </div>
            <p className="text-sm text-slate-600 mt-1">
              Every DOI, author and date is checked against academic databases before it reaches the AI synthesis.
            </p>
          </div>
          <div className="bg-white border border-slate-200 rounded-xl p-4">
            <div className="text-xs font-bold uppercase tracking-wider text-teal-700">
              2. No Weekly Repeats
            </div>
            <p className="text-sm text-slate-600 mt-1">
              A unique key per subscription plus a canonical DOI/URL hash prevents resending in future weeks.
            </p>
          </div>
          <div className="bg-white border border-slate-200 rounded-xl p-4">
            <div className="text-xs font-bold uppercase tracking-wider text-teal-700">
              3. Clean E-mail + Web Digest
            </div>
            <p className="text-sm text-slate-600 mt-1">
              Sent through Gmail SMTP (app password) with the week's references and a link to the full analysis.
            </p>
          </div>
        </div>
      </section>

      {/* Main Subscription Form */}
      <SubscriptionForm />
    </div>
  );
}
