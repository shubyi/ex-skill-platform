"use client";

import { AuthGuard } from "@/components/auth-guard";
import { TopBar } from "@/components/topbar";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useBilling, useLedger } from "@/lib/queries";

export default function BillingPage() {
  const billing = useBilling();
  const ledger = useLedger();

  return (
    <AuthGuard>
      <TopBar />
      <main className="mx-auto max-w-3xl space-y-4 px-4 py-8">
        <Card>
          <CardHeader>
            <CardTitle>账户余额</CardTitle>
          </CardHeader>
          <CardContent className="space-y-1 text-sm">
            <p>计划：{billing.data?.plan ?? "—"}</p>
            <p>剩余 credits：{billing.data?.credits_remaining ?? "—"}</p>
            <p>累计获得：{billing.data?.credits_total ?? "—"}</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>明细</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="space-y-1 text-sm">
              {(ledger.data || []).map((row: any) => (
                <li key={row.id} className="flex justify-between border-b border-border py-1">
                  <span>{row.action}</span>
                  <span className={row.credits_delta < 0 ? "text-destructive" : "text-emerald-600"}>
                    {row.credits_delta > 0 ? "+" : ""}
                    {row.credits_delta}
                  </span>
                  <span className="text-xs text-muted-foreground">{row.created_at}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </main>
    </AuthGuard>
  );
}
