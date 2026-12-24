import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "SciDigest — Curadoria Científica Semanal Fundamentada",
  description:
    "Descoberta acadêmica com validação de DOI (OpenAlex, PubMed, arXiv, Crossref), síntese estruturada via Gemini API e entrega semanal por e-mail.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="pt-BR">
      <body className="min-h-screen flex flex-col antialiased">
        <header className="border-b border-slate-200 bg-white/90 backdrop-blur sticky top-0 z-30">
          <div className="max-w-6xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between">
            <Link href="/" className="flex items-center gap-2.5 group">
              <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-slate-900 to-teal-700 flex items-center justify-center text-white font-bold text-sm shadow-sm">
                SD
              </div>
              <div>
                <span className="font-bold text-slate-900 tracking-tight text-lg group-hover:text-teal-700 transition-colors">
                  SciDigest
                </span>
                <span className="hidden sm:inline-block ml-2 text-xs text-slate-500 border-l border-slate-200 pl-2">
                  Curadoria Científica Verificada
                </span>
              </div>
            </Link>
            <nav className="flex items-center gap-4 text-sm text-slate-600">
              <Link href="/" className="hover:text-teal-700 font-medium transition-colors">
                Nova Assinatura
              </Link>
            </nav>
          </div>
        </header>

        <main className="flex-1">{children}</main>

        <footer className="border-t border-slate-200 bg-white mt-16">
          <div className="max-w-6xl mx-auto px-4 sm:px-6 py-6 text-xs text-slate-500 flex flex-col sm:flex-row justify-between gap-2">
            <span>SciDigest · OpenAlex + PubMed + arXiv + Crossref + Gemini API</span>
            <span>Deduplicação semanal por DOI/URL canônica &middot; Entrega SMTP Gmail</span>
          </div>
        </footer>
      </body>
    </html>
  );
}
