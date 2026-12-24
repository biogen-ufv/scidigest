"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  COMMON_TIMEZONES,
  DAY_OPTIONS,
  SOURCE_OPTIONS,
  SubscriptionResponse,
  confirmSubscription,
  deleteSubscription,
  describeFinishedDigest,
  fetchSubscriptionForManage,
  runCurationAndWait,
  sendTestEmail,
  updateSubscription,
} from "@/lib/api";

export function ManageSubscriptionPanel({ manageToken }: { manageToken: string }) {
  const router = useRouter();
  const [sub, setSub] = useState<SubscriptionResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  // Editable fields
  const [topic, setTopic] = useState("");
  const [keywordsText, setKeywordsText] = useState("");
  const [sources, setSources] = useState<string[]>([]);
  const [dayOfWeek, setDayOfWeek] = useState(0);
  const [preferredTime, setPreferredTime] = useState("08:00");
  const [timezone, setTimezone] = useState("America/Sao_Paulo");
  const [maxArticles, setMaxArticles] = useState(6);
  const [lookbackDays, setLookbackDays] = useState(14);
  const [isActive, setIsActive] = useState(true);

  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState(false);
  const [testingEmail, setTestingEmail] = useState(false);
  const [sendEmailOnRun, setSendEmailOnRun] = useState(true);
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const data = await fetchSubscriptionForManage(manageToken);
        setSub(data);
        setTopic(data.topic);
        setKeywordsText(data.keywords.join(", "));
        const validSourceIds = new Set(SOURCE_OPTIONS.map((o) => o.id));
        setSources(data.sources.filter((s) => validSourceIds.has(s)));
        setDayOfWeek(data.day_of_week);
        setPreferredTime(data.preferred_time);
        setTimezone(data.timezone);
        setMaxArticles(data.max_articles);
        setLookbackDays(data.lookback_days);
        setIsActive(data.is_active);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Assinatura não encontrada.");
      } finally {
        setLoading(false);
      }
    }
    void load();
  }, [manageToken]);

  function toggleSource(id: string) {
    setSources((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFeedback(null);
    setError(null);
    try {
      const updated = await updateSubscription(manageToken, {
        topic: topic.trim(),
        keywords: keywordsText
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        sources,
        day_of_week: dayOfWeek,
        preferred_time: preferredTime,
        timezone,
        max_articles: maxArticles,
        lookback_days: lookbackDays,
        is_active: isActive,
      });
      setSub(updated);
      setFeedback("Preferências salvas com sucesso.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao salvar alterações.");
    } finally {
      setSaving(false);
    }
  }

  async function handleRunNow() {
    setRunning(true);
    setFeedback(null);
    setError(null);
    try {
      const digest = await runCurationAndWait(manageToken, { send_email: sendEmailOnRun });
      if (digest.status === "failed") {
        setError(describeFinishedDigest(digest));
      } else {
        setFeedback(describeFinishedDigest(digest));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Falha ao executar curadoria manual.");
    } finally {
      setRunning(false);
    }
  }

  async function handleConfirm() {
    setConfirming(true);
    setFeedback(null);
    setError(null);
    try {
      const updated = await confirmSubscription(manageToken);
      setSub(updated);
      setFeedback("Assinatura confirmada! Os envios semanais estão ativos.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao confirmar assinatura.");
    } finally {
      setConfirming(false);
    }
  }

  async function handleTestEmail() {
    setTestingEmail(true);
    setFeedback(null);
    setError(null);
    try {
      const res = await sendTestEmail(manageToken);
      setFeedback(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao testar envio de e-mail.");
    } finally {
      setTestingEmail(false);
    }
  }

  async function handleDelete() {
    if (!window.confirm("Tem certeza que deseja excluir esta assinatura e todo o histórico?")) {
      return;
    }
    try {
      await deleteSubscription(manageToken);
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao excluir assinatura.");
    }
  }

  if (loading) {
    return (
      <div className="max-w-4xl mx-auto px-4 py-16 text-center text-sm text-slate-500">
        Carregando configurações da assinatura...
      </div>
    );
  }

  if (error && !sub) {
    return (
      <div className="max-w-3xl mx-auto px-4 py-16">
        <div className="p-6 rounded-2xl bg-red-50 border border-red-200 text-red-800">
          <h2 className="font-bold text-lg">Token inválido ou assinatura removida</h2>
          <p className="text-sm mt-1">{error}</p>
        </div>
      </div>
    );
  }

  if (!sub) return null;

  const tzList = COMMON_TIMEZONES.includes(timezone)
    ? COMMON_TIMEZONES
    : [timezone, ...COMMON_TIMEZONES];

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 py-8 space-y-6">
      {/* Header & Quick Actions */}
      <div className="bg-white border border-slate-200 rounded-2xl p-6 shadow-sm space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <span className="text-xs font-semibold uppercase tracking-wider text-teal-700">
              Gerenciar Assinatura
            </span>
            <h1 className="text-2xl font-bold text-slate-900 mt-1">{sub.topic}</h1>
            <p className="text-sm text-slate-500 mt-0.5">Entrega configurada para {sub.email}</p>
          </div>
          <Link
            href={`/digest/${sub.access_token}`}
            className="px-4 py-2.5 rounded-xl bg-slate-900 hover:bg-teal-800 text-white text-sm font-semibold transition-colors"
          >
            Abrir Página de Resumos →
          </Link>
        </div>

        {!sub.is_confirmed && (
          <div className="p-4 rounded-xl bg-amber-50 border border-amber-200 flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-amber-900">
              Esta assinatura ainda não foi confirmada. Confirme para começar a receber a curadoria
              semanal em <strong>{sub.email}</strong>.
            </p>
            <button
              type="button"
              disabled={confirming}
              onClick={handleConfirm}
              className="px-4 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-700 disabled:opacity-60 text-white text-sm font-semibold transition-colors"
            >
              {confirming ? "Confirmando..." : "Confirmar assinatura"}
            </button>
          </div>
        )}

        {feedback && (
          <div className="p-3.5 rounded-xl bg-teal-50 border border-teal-200 text-sm text-teal-900">
            {feedback}
          </div>
        )}
        {error && (
          <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-sm text-red-800">
            {error}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-slate-100">
          <button
            type="button"
            disabled={running || !sub.is_confirmed}
            onClick={handleRunNow}
            className="px-4 py-2.5 rounded-xl bg-teal-700 hover:bg-teal-800 disabled:opacity-60 text-white text-sm font-semibold transition-colors"
          >
            {running ? "Executando curadoria..." : "Executar Curadoria Agora"}
          </button>

          <label className="inline-flex items-center gap-2 text-xs text-slate-600">
            <input
              type="checkbox"
              checked={sendEmailOnRun}
              onChange={(e) => setSendEmailOnRun(e.target.checked)}
              className="rounded accent-teal-700"
            />
            Enviar e-mail ao concluir
          </label>

          <button
            type="button"
            disabled={testingEmail || !sub.is_confirmed}
            onClick={handleTestEmail}
            className="ml-auto px-4 py-2 rounded-xl border border-slate-300 hover:bg-slate-50 disabled:opacity-60 text-slate-700 text-xs font-semibold transition-colors"
          >
            {testingEmail ? "Enviando teste..." : "Testar E-mail (Gmail SMTP)"}
          </button>
        </div>
      </div>

      {/* Settings Form */}
      <form
        onSubmit={handleSave}
        className="bg-white border border-slate-200 rounded-2xl p-6 shadow-sm space-y-5"
      >
        <div className="flex items-center justify-between border-b border-slate-100 pb-4">
          <h2 className="text-lg font-bold text-slate-900">Preferências e Agendamento</h2>
          <label className="inline-flex items-center gap-2 text-sm font-medium text-slate-700">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
              className="accent-teal-700 w-4 h-4"
            />
            Assinatura ativa
          </label>
        </div>

        <div>
          <label className="block text-sm font-semibold text-slate-800 mb-1.5">Tópico</label>
          <input
            type="text"
            required
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm"
          />
        </div>

        <div>
          <label className="block text-sm font-semibold text-slate-800 mb-1.5">
            Palavras-chave (vírgula)
          </label>
          <input
            type="text"
            value={keywordsText}
            onChange={(e) => setKeywordsText(e.target.value)}
            className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm"
          />
        </div>

        <div>
          <label className="block text-sm font-semibold text-slate-800 mb-2">Fontes</label>
          <div className="flex flex-wrap gap-2">
            {SOURCE_OPTIONS.map((opt) => {
              const checked = sources.includes(opt.id);
              return (
                <button
                  key={opt.id}
                  type="button"
                  title={opt.desc}
                  onClick={() => toggleSource(opt.id)}
                  className={`px-3.5 py-2 rounded-xl border text-xs font-semibold transition-colors ${
                    checked
                      ? "border-teal-600 bg-teal-50 text-teal-800"
                      : "border-slate-200 text-slate-500 hover:border-slate-300"
                  }`}
                >
                  {checked ? "✓ " : ""}
                  {opt.label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="grid sm:grid-cols-3 gap-4">
          <div>
            <label className="block text-sm font-semibold text-slate-800 mb-1.5">Dia</label>
            <select
              value={dayOfWeek}
              onChange={(e) => setDayOfWeek(Number(e.target.value))}
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm bg-white"
            >
              {DAY_OPTIONS.map((d) => (
                <option key={d.value} value={d.value}>
                  {d.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-sm font-semibold text-slate-800 mb-1.5">Horário</label>
            <input
              type="time"
              value={preferredTime}
              onChange={(e) => setPreferredTime(e.target.value)}
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm"
            />
          </div>
          <div>
            <label className="block text-sm font-semibold text-slate-800 mb-1.5">Fuso horário</label>
            <select
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm bg-white"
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
            <label className="block text-sm font-semibold text-slate-800 mb-1">
              Máximo de artigos por edição ({maxArticles})
            </label>
            <input
              type="range"
              min={1}
              max={15}
              value={maxArticles}
              onChange={(e) => setMaxArticles(Number(e.target.value))}
              className="w-full accent-teal-700"
            />
          </div>
          <div>
            <label className="block text-sm font-semibold text-slate-800 mb-1">
              Janela de busca ({lookbackDays} dias)
            </label>
            <input
              type="range"
              min={3}
              max={30}
              value={lookbackDays}
              onChange={(e) => setLookbackDays(Number(e.target.value))}
              className="w-full accent-teal-700"
            />
          </div>
        </div>

        <div className="flex items-center justify-between pt-4 border-t border-slate-100">
          <button
            type="button"
            onClick={handleDelete}
            className="text-xs font-semibold text-red-600 hover:text-red-800 underline"
          >
            Excluir assinatura permanentemente
          </button>

          <button
            type="submit"
            disabled={saving}
            className="px-5 py-2.5 rounded-xl bg-teal-700 hover:bg-teal-800 disabled:opacity-60 text-white text-sm font-semibold transition-colors"
          >
            {saving ? "Salvando..." : "Salvar Alterações"}
          </button>
        </div>
      </form>
    </div>
  );
}
