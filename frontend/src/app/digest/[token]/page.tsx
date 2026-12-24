import { Suspense } from "react";
import { DigestViewer } from "@/components/DigestViewer";

export default async function DigestPage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;
  return (
    <Suspense
      fallback={
        <div className="max-w-5xl mx-auto px-4 py-16 text-center text-sm text-slate-500">
          Carregando edição...
        </div>
      }
    >
      <DigestViewer accessToken={token} />
    </Suspense>
  );
}
