"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { AuthGuard } from "@/components/auth-guard";
import { TopBar } from "@/components/topbar";
import { useAuth } from "@/lib/auth";

const TABS = [
  { href: "/admin/users", label: "用户" },
  { href: "/admin/settings", label: "系统设置" },
  { href: "/admin/audit", label: "审计日志" },
  { href: "/admin/moderation", label: "内容审核" },
];

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const user = useAuth((s) => s.user);

  useEffect(() => {
    if (user && user.role !== "admin") {
      router.replace("/dashboard");
    }
  }, [user, router]);

  if (user && user.role !== "admin") return null;

  return (
    <AuthGuard>
      <TopBar />
      <main className="mx-auto max-w-[1200px] px-6 py-8">
        <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">管理后台</h1>
            <p className="text-sm text-muted-foreground">用户、审计与内容审核</p>
          </div>
          <nav className="flex flex-wrap gap-2 rounded-full bg-white/60 p-1 shadow-sm backdrop-blur">
            {TABS.map((t) => {
              const active = pathname === t.href || pathname?.startsWith(t.href + "/");
              return (
                <Link
                  key={t.href}
                  href={t.href}
                  className={`rounded-full px-4 py-1.5 text-sm transition ${
                    active
                      ? "bg-gradient-to-r from-rose-500 to-orange-400 text-white shadow"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {t.label}
                </Link>
              );
            })}
          </nav>
        </header>
        {children}
      </main>
    </AuthGuard>
  );
}
