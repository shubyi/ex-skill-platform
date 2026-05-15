"use client";

import Link from "next/link";
import { useRouter, usePathname } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { useBilling } from "@/lib/queries";
import { Button } from "./ui/button";

export function TopBar() {
  const router = useRouter();
  const pathname = usePathname();
  const { user, clear } = useAuth();
  const billing = useBilling();

  if (!user) return null;

  const navLink = (href: string, label: string) => {
    const active = pathname === href || pathname?.startsWith(href + "/");
    return (
      <Link
        href={href}
        className={`relative rounded-full px-3 py-1.5 text-sm transition ${
          active
            ? "bg-white/80 text-foreground shadow-sm"
            : "text-muted-foreground hover:text-foreground hover:bg-white/40"
        }`}
      >
        {label}
      </Link>
    );
  };

  return (
    <header className="sticky top-0 z-40 border-b border-white/40 bg-white/60 backdrop-blur-xl">
      <div className="mx-auto flex h-16 max-w-[1400px] items-center justify-between px-6">
        <div className="flex items-center gap-8">
          <Link href="/dashboard" className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-2xl bg-gradient-to-br from-pink-400 via-rose-400 to-orange-300 text-base shadow-md">
              ✦
            </span>
            <span className="text-base font-semibold tracking-tight gradient-text">
              拾忆
            </span>
          </Link>
          <nav className="hidden items-center gap-1 md:flex">
            {navLink("/dashboard", "角色")}
            {navLink("/settings/bot", "机器人")}
            {navLink("/settings/billing", "账户")}
            {navLink("/settings/privacy", "隐私")}
            {user.role === "admin" && navLink("/admin/users", "管理")}
          </nav>
        </div>
        <div className="flex items-center gap-3">
          {billing.data && (
            <span className="hidden items-center gap-1.5 rounded-full bg-gradient-to-r from-pink-100 to-orange-100 px-3 py-1 text-xs font-medium text-rose-700 shadow-sm sm:inline-flex">
              <span>♡</span>
              {billing.data.credits_remaining} credits
            </span>
          )}
          <div className="hidden items-center gap-2 rounded-full border border-white/50 bg-white/60 px-3 py-1 text-xs text-muted-foreground sm:flex">
            <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gradient-to-br from-rose-300 to-orange-300 text-[10px] font-semibold text-white">
              {(user.display_name || user.email)[0]?.toUpperCase()}
            </span>
            <span className="max-w-[140px] truncate">{user.email}</span>
          </div>
          <Button
            variant="ghost"
            size="sm"
            className="rounded-full text-muted-foreground hover:text-foreground"
            onClick={() => {
              clear();
              router.push("/login");
            }}
          >
            退出
          </Button>
        </div>
      </div>
    </header>
  );
}
