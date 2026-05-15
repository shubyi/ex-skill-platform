"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { BetaAgreementModal } from "./beta-agreement-modal";

export function AuthGuard({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const token = useAuth((s) => s.token);
  // ALWAYS start as false. The lazy-init useState that called
  // hasHydrated() synchronously returned true on first client render — but
  // because React 18 forces useSyncExternalStore to return the SERVER snapshot
  // on the first client render (token=null) for hydration consistency, the
  // useEffect below would briefly see (hydrated=true, token=null) and bounce
  // the user to /login before the real persisted token shows up. Forcing
  // hydrated=false on first render gives the store one extra render to settle.
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    if (useAuth.persist.hasHydrated()) {
      setHydrated(true);
      return;
    }
    const unsub = useAuth.persist.onFinishHydration(() => setHydrated(true));
    return unsub;
  }, []);

  useEffect(() => {
    if (hydrated && !token) router.replace("/login");
  }, [hydrated, token, router]);

  if (!hydrated || !token) return null;
  return (
    <>
      {children}
      <BetaAgreementModal />
    </>
  );
}
