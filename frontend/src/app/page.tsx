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
            Curadoria Científica Semanal{" "}
            <span className="text-teal-700">sem alucinação de referências</span>
          </h1>
          <p className="text-base text-slate-600 leading-relaxed">
            Combine busca acadêmica real (OpenAlex, Semantic Scholar, Europe PMC, PubMed, SciELO,
            arXiv e validação de DOI via Crossref) com síntese estruturada pela Gemini API. Receba
            toda semana apenas artigos inéditos no seu horário local, com página dedicada e
            histórico permanente.
          </p>
        </div>

        {/* Feature Pillars */}
        <div className="grid sm:grid-cols-3 gap-4 pt-2">
          <div className="bg-white border border-slate-200 rounded-xl p-4">
            <div className="text-xs font-bold uppercase tracking-wider text-teal-700">
              1. Metadados Verificados
            </div>
            <p className="text-sm text-slate-600 mt-1">
              Cada DOI, autor e data é checado em bases acadêmicas antes de entrar na síntese da IA.
            </p>
          </div>
          <div className="bg-white border border-slate-200 rounded-xl p-4">
            <div className="text-xs font-bold uppercase tracking-wider text-teal-700">
              2. Zero Repetição Semanal
            </div>
            <p className="text-sm text-slate-600 mt-1">
              Chave única por assinatura + hash canônico de DOI/URL impede reenvios em semanas futuras.
            </p>
          </div>
          <div className="bg-white border border-slate-200 rounded-xl p-4">
            <div className="text-xs font-bold uppercase tracking-wider text-teal-700">
              3. E-mail Limpo + Digest Web
            </div>
            <p className="text-sm text-slate-600 mt-1">
              Envio via Gmail SMTP (senha de app) com referências da semana e link para a análise completa.
            </p>
          </div>
        </div>
      </section>

      {/* Main Subscription Form */}
      <SubscriptionForm />
    </div>
  );
}
