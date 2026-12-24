"use client";

import { useEffect, useState } from "react";
import { HealthStatus, fetchHealth } from "@/lib/api";

export function HealthBanner() {
  const [health, setHealth] = useState<HealthStatus | null>(null);

  useEffect(() => {
    fetchHealth()
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  if (!health) return null;

  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-white border border-slate-200 text-slate-700">
        <span className="w-2 h-2 rounded-full bg-emerald-500" />
        API Online
      </span>
      <span
        className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full border ${
          health.gemini_configured
            ? "bg-emerald-50 border-emerald-200 text-emerald-800"
            : "bg-amber-50 border-amber-200 text-amber-800"
        }`}
      >
        Gemini: {health.gemini_configured ? "Ativo" : "Modo contingência (.env)"}
      </span>
      <span
        className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full border ${
          health.smtp_configured
            ? "bg-emerald-50 border-emerald-200 text-emerald-800"
            : "bg-amber-50 border-amber-200 text-amber-800"
        }`}
      >
        Gmail SMTP: {health.smtp_configured ? "Configurado" : "Aguardando credenciais"}
      </span>
    </div>
  );
}
