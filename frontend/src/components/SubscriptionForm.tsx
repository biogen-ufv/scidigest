"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  COMMON_TIMEZONES,
  DAY_OPTIONS,
  DEFAULT_SOURCES,
  SOURCE_OPTIONS,
  SubscriptionResponse,
  createSubscription,
  describeFinishedDigest,
  runCurationAndWait,
} from "@/lib/api";

export function SubscriptionForm() {
  const [email, setEmail] = useState("");
  const [topic, setTopic] = useState("");
  const [keywordsText, setKeywordsText] = useState("");
  const [sources, setSources] = useState<string[]>(DEFAULT_SOURCES);
  const [language, setLanguage] = useState("pt-BR");
  const [dayOfWeek, setDayOfWeek] = useState(0);
  const [preferredTime, setPreferredTime] = useState("08:00");
  const [timezone, setTimezone] = useState("America/Sao_Paulo");
  const [maxArticles, setMaxArticles] = useState(6);
  const [lookbackDays, setLookbackDays] = useState(14);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<SubscriptionResponse | null>(null);

  const [runningFirst, setRunningFirst] = useState(false);
  const [runResultMsg, setRunResultMsg] = useState<string | null>(null);

  useEffect(() => {
    try {
      const detected = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (detected) setTimezone(detected);
    } catch {
      // keep default America/Sao_Paulo
    }
  }, []);

  function toggleSource(id: string) {
    setSources((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (sources.length === 0) {
      setError("Selecione pelo menos uma fonte científica.");
      return;
    }
    setSubmitting(true);
    try {
      const keywords = keywordsText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);

      const response = await createSubscription({
        email: email.trim(),
        topic: topic.trim(),
        keywords,
        preferred_domains: [],
        sources,
        language,
        day_of_week: dayOfWeek,
        preferred_time: preferredTime,
        timezone,
        lead_minutes: 30,
        max_articles: maxArticles,
        lookback_days: lookbackDays,
      });
      setCreated(response);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao criar assinatura.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRunFirstCuration() {
    if (!created) return;
    setRunningFirst(true);
    setRunResultMsg(null);
    try {
      const digest = await runCurationAndWait(created.manage_token, { send_email: true });
      setRunResultMsg(describeFinishedDigest(digest));
    } catch (err) {
      setRunResultMsg(err instanceof Error ? err.message : "Erro ao executar curadoria.");
    } finally {
      setRunningFirst(false);
    }
  }

  if (created?.confirmation_required) {
    return (
      <div className="bg-white border border-teal-200 rounded-2xl shadow-sm p-6 sm:p-8 space-y-4">
        <div className="flex items-start gap-3">
          <div className="w-10 h-10 rounded-full bg-teal-100 text-teal-800 flex items-center justify-center font-bold text-lg shrink-0">
            ✉
          </div>
          <div>
            <h2 className="text-xl font-bold text-slate-900">Confirme seu e-mail</h2>
            <p className="text-sm text-slate-600 mt-1">
              Enviamos uma mensagem para <strong>{created.email}</strong> com o link para confirmar a
              assinatura de <strong>{created.topic}</strong>. Os envios semanais só começam depois da
              confirmação.
            </p>
            <p className="text-xs text-slate-500 mt-3">
              Guarde esse e-mail: o mesmo link serve para gerenciar ou cancelar a assinatura. Não
              chegou? Confira a caixa de spam.
            </p>
          </div>
        </div>
      </div>
    );
  }

  if (created) {
    const dayLabel = DAY_OPTIONS.find((d) => d.value === created.day_of_week)?.label ?? "";
    return (
      <div className="bg-white border border-teal-200 rounded-2xl shadow-sm p-6 sm:p-8 space-y-6">
        <div className="flex items-start gap-3">
          <div className="w-10 h-10 rounded-full bg-teal-100 text-teal-800 flex items-center justify-center font-bold text-lg shrink-0">
            ✓
          </div>
          <div>
            <h2 className="text-xl font-bold text-slate-900">Assinatura Científica Criada!</h2>
            <p className="text-sm text-slate-600 mt-1">
              Tópico <strong>{created.topic}</strong> agendado para toda{" "}
              <strong>
                {dayLabel} às {created.preferred_time}
              </strong>{" "}
              ({created.timezone}).
            </p>
          </div>
        </div>

        <div className="grid sm:grid-cols-2 gap-4">
          <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Página Dedicada de Resumos (compartilhável)
            </div>
            <Link
              href={`/digest/${created.access_token}`}
              className="mt-1.5 block text-sm font-mono text-teal-700 hover:underline break-all"
            >
              {created.digest_url}
            </Link>
          </div>

          <div className="p-4 rounded-xl bg-amber-50/60 border border-amber-200">
            <div className="text-xs font-semibold uppercase tracking-wider text-amber-800">
              Link Privado de Gerenciamento (guarde este link)
            </div>
            <Link
              href={`/manage/${created.manage_token}`}
              className="mt-1.5 block text-sm font-mono text-amber-900 hover:underline break-all"
            >
              {created.manage_url}
            </Link>
          </div>
        </div>

        {runResultMsg && (
          <div className="p-4 rounded-xl bg-teal-50 border border-teal-200 text-sm text-teal-900">
            {runResultMsg}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3 pt-2">
          <button
            type="button"
            disabled={runningFirst}
            onClick={handleRunFirstCuration}
            className="px-5 py-2.5 rounded-xl bg-teal-700 hover:bg-teal-800 disabled:opacity-60 text-white font-semibold text-sm transition-colors shadow-sm"
          >
            {runningFirst ? "Buscando artigos e sintetizando..." : "Executar Primeira Curadoria Agora"}
          </button>

          <Link
            href={`/digest/${created.access_token}`}
            className="px-5 py-2.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white font-semibold text-sm transition-colors"
          >
            Abrir Página de Resumos →
          </Link>

          <Link
            href={`/manage/${created.manage_token}`}
            className="px-4 py-2.5 rounded-xl border border-slate-300 hover:bg-slate-50 text-slate-700 font-medium text-sm transition-colors"
          >
            Gerenciar Assinatura
          </Link>

          <button
            type="button"
            onClick={() => {
              setCreated(null);
              setRunResultMsg(null);
            }}
            className="ml-auto text-sm text-slate-500 hover:text-slate-800 underline"
          >
            Criar outra assinatura
          </button>
        </div>
      </div>
    );
  }

  const tzList = COMMON_TIMEZONES.includes(timezone)
    ? COMMON_TIMEZONES
    : [timezone, ...COMMON_TIMEZONES];

  return (
    <form
      onSubmit={handleSubmit}
      className="bg-white border border-slate-200 rounded-2xl shadow-sm p-6 sm:p-8 space-y-6"
    >
      <div>
        <h2 className="text-xl font-bold text-slate-900">Configure sua Curadoria Semanal</h2>
        <p className="text-sm text-slate-500 mt-1">
          Receba semanalmente apenas artigos inéditos, validados por DOI/metadados acadêmicos e sintetizados de forma estruturada.
        </p>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="grid sm:grid-cols-2 gap-5">
        <div>
          <label className="block text-sm font-semibold text-slate-800 mb-1.5">
            E-mail de entrega *
          </label>
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="pesquisador@universidade.edu.br"
            className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600 focus:border-teal-600"
          />
        </div>

        <div>
          <label className="block text-sm font-semibold text-slate-800 mb-1.5">
            Idioma dos resumos
          </label>
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-600"
          >
            <option value="pt-BR">Português (Brasil)</option>
            <option value="en-US">English</option>
            <option value="es-ES">Español</option>
          </select>
        </div>
      </div>

      <div>
        <label className="block text-sm font-semibold text-slate-800 mb-1.5">
          Tema / Tópico de pesquisa *
        </label>
        <input
          type="text"
          required
          minLength={3}
          maxLength={300}
          value={topic}
          onChange={(e) => setTopic(e.target.value)}
          placeholder="Ex.: Mitogenômica e filogenômica de peixes neotropicais com sequenciamento nanopore"
          className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600"
        />
      </div>

      <div>
        <label className="block text-sm font-semibold text-slate-800 mb-1.5">
          Palavras-chave complementares <span className="text-slate-400 font-normal">(opcional)</span>
        </label>
        <input
          type="text"
          value={keywordsText}
          onChange={(e) => setKeywordsText(e.target.value)}
          placeholder="Oxford Nanopore, mitogenome, eDNA, Characiformes"
          className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600"
        />
        <p className="text-xs text-slate-400 mt-1">Separe por vírgulas.</p>
      </div>

      <div>
        <label className="block text-sm font-semibold text-slate-800 mb-2">
          Fontes de descoberta & validação
        </label>
        <div className="grid sm:grid-cols-2 gap-3">
          {SOURCE_OPTIONS.map((opt) => {
            const active = sources.includes(opt.id);
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => toggleSource(opt.id)}
                className={`text-left p-3.5 rounded-xl border transition-all ${
                  active
                    ? "border-teal-600 bg-teal-50/70 ring-1 ring-teal-600"
                    : "border-slate-200 hover:border-slate-300 bg-white"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-slate-900">{opt.label}</span>
                  <span
                    className={`w-4 h-4 rounded flex items-center justify-center text-xs shrink-0 ${
                      active ? "bg-teal-700 text-white" : "border border-slate-300"
                    }`}
                  >
                    {active ? "✓" : ""}
                  </span>
                </div>
                <p className="text-xs text-slate-500 mt-1">{opt.desc}</p>
              </button>
            );
          })}
        </div>
      </div>

      <div className="grid sm:grid-cols-3 gap-4 pt-2 border-t border-slate-100">
        <div>
          <label className="block text-sm font-semibold text-slate-800 mb-1.5">
            Dia da semana
          </label>
          <select
            value={dayOfWeek}
            onChange={(e) => setDayOfWeek(Number(e.target.value))}
            className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-600"
          >
            {DAY_OPTIONS.map((d) => (
              <option key={d.value} value={d.value}>
                {d.label}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="block text-sm font-semibold text-slate-800 mb-1.5">
            Horário local do e-mail
          </label>
          <input
            type="time"
            value={preferredTime}
            onChange={(e) => setPreferredTime(e.target.value)}
            required
            className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600"
          />
        </div>

        <div>
          <label className="block text-sm font-semibold text-slate-800 mb-1.5">
            Fuso horário (IANA)
          </label>
          <select
            value={timezone}
            onChange={(e) => setTimezone(e.target.value)}
            className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-600"
          >
            {tzList.map((tz) => (
              <option key={tz} value={tz}>
                {tz}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="grid sm:grid-cols-2 gap-4">
        <div>
          <label className="block text-sm font-semibold text-slate-800 mb-1.5">
            Máximo de artigos por edição ({maxArticles})
          </label>
          <input
            type="range"
            min={3}
            max={12}
            value={maxArticles}
            onChange={(e) => setMaxArticles(Number(e.target.value))}
            className="w-full accent-teal-700"
          />
        </div>

        <div>
          <label className="block text-sm font-semibold text-slate-800 mb-1.5">
            Janela temporal de busca ({lookbackDays} dias)
          </label>
          <input
            type="range"
            min={7}
            max={21}
            value={lookbackDays}
            onChange={(e) => setLookbackDays(Number(e.target.value))}
            className="w-full accent-teal-700"
          />
        </div>
      </div>

      <div className="flex items-center justify-end pt-2">
        <button
          type="submit"
          disabled={submitting}
          className="px-6 py-3 rounded-xl bg-teal-700 hover:bg-teal-800 disabled:opacity-60 text-white font-semibold text-sm shadow-sm transition-colors"
        >
          {submitting ? "Criando assinatura..." : "Criar Assinatura e Página de Resumos"}
        </button>
      </div>
    </form>
  );
}
