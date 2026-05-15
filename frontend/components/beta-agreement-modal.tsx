"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  BETA_AGREEMENT_MARKDOWN,
  BETA_AGREEMENT_VERSION,
} from "@/lib/beta-agreement";
import { MarkdownLite } from "@/components/markdown-lite";
import { Button } from "@/components/ui/button";

const SKIP_KEY = "shiyi.beta-agreement.last-shown";

function todayStr(): string {
  return new Date().toISOString().slice(0, 10); // YYYY-MM-DD
}

/** Determines whether the modal should be shown for the current user.
 *  - If user already accepted the current version → never show.
 *  - Otherwise show at most once per calendar day (localStorage). */
function shouldShow(user: { beta_agreement_version?: string | null } | null): boolean {
  if (!user) return false;
  if (user.beta_agreement_version === BETA_AGREEMENT_VERSION) return false;
  if (typeof window === "undefined") return false;
  const last = localStorage.getItem(SKIP_KEY);
  return last !== todayStr();
}

export function BetaAgreementModal() {
  const router = useRouter();
  const user = useAuth((s) => s.user);
  const setUser = useAuth((s) => s.setUser);
  const clear = useAuth((s) => s.clear);
  const [open, setOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (shouldShow(user)) {
      setOpen(true);
      // Mark "shown today" so closing the tab also counts as "seen today".
      localStorage.setItem(SKIP_KEY, todayStr());
    }
  }, [user?.id, user?.beta_agreement_version]);

  if (!open || !user) return null;

  const accept = async () => {
    setSubmitting(true);
    try {
      await apiFetch("/auth/agreement/accept", { method: "POST" });
      setUser({ ...user, beta_agreement_version: BETA_AGREEMENT_VERSION });
      setOpen(false);
    } catch {
      setSubmitting(false);
    }
  };

  const closeForToday = () => {
    // Already wrote today's date in the open effect, just close.
    setOpen(false);
  };

  const logout = () => {
    clear();
    router.replace("/login");
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm">
      <div className="flex max-h-[88vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-border/60 px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold tracking-tight">📋 内测用户协议</h2>
            <p className="text-xs text-muted-foreground">
              版本 v{BETA_AGREEMENT_VERSION} · 一天弹一次，请认真阅读
            </p>
          </div>
        </div>

        <div className="scrollbar-thin flex-1 overflow-y-auto bg-rose-50/30 px-6 py-5">
          <MarkdownLite source={BETA_AGREEMENT_MARKDOWN} />
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border/60 bg-white px-6 py-4">
          <Button variant="ghost" onClick={logout} className="text-rose-600 hover:bg-rose-50">
            退出登录
          </Button>
          <Button variant="outline" onClick={closeForToday}>
            今天先看到这
          </Button>
          <Button onClick={accept} disabled={submitting}>
            {submitting ? "提交中…" : "我已阅读并同意"}
          </Button>
        </div>
      </div>
    </div>
  );
}
