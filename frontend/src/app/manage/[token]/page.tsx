import { ManageSubscriptionPanel } from "@/components/ManageSubscriptionPanel";

export default async function ManagePage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;
  return <ManageSubscriptionPanel manageToken={token} />;
}
