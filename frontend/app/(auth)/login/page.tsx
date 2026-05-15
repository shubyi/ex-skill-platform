"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { apiFetch, ApiError } from "@/lib/api";
import { useAuth, type AuthUser } from "@/lib/auth";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";
import { CaptchaField, type CaptchaState } from "@/components/captcha-field";

const EMPTY_CAPTCHA: CaptchaState = { required: false, captchaId: null, answer: "" };

export default function LoginPage() {
  const router = useRouter();
  const setSession = useAuth((s) => s.setSession);
  const existingToken = useAuth((s) => s.token);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [captcha, setCaptcha] = useState<CaptchaState>(EMPTY_CAPTCHA);
  const probeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    const decide = () => {
      if (useAuth.persist.hasHydrated() && useAuth.getState().token) {
        router.replace("/dashboard");
      }
    };
    decide();
    const unsub = useAuth.persist.onFinishHydration(decide);
    return unsub;
  }, [router]);

  // Re-check on token state changes (e.g., when persist hydrates).
  useEffect(() => {
    if (existingToken && useAuth.persist.hasHydrated()) {
      router.replace("/dashboard");
    }
  }, [existingToken, router]);

  // Pre-probe whether captcha is required (after user types email or on every IP-fail trigger)
  useEffect(() => {
    if (probeTimer.current) clearTimeout(probeTimer.current);
    probeTimer.current = setTimeout(async () => {
      try {
        const qs = email ? `?email=${encodeURIComponent(email)}` : "";
        const res = await apiFetch<{ required: boolean }>(`/auth/captcha/required${qs}`, {
          skipAuth: true,
        });
        setCaptcha((c) => (res.required && !c.required ? { ...EMPTY_CAPTCHA, required: true } : c));
      } catch {
        /* ignore */
      }
    }, 350);
    return () => {
      if (probeTimer.current) clearTimeout(probeTimer.current);
    };
  }, [email]);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await apiFetch<{ access_token: string; user: AuthUser }>("/auth/login", {
        method: "POST",
        skipAuth: true,
        body: {
          email,
          password,
          captcha_id: captcha.captchaId || undefined,
          captcha_answer: captcha.answer || undefined,
        },
      });
      setSession(res.access_token, res.user);
      router.replace("/dashboard");
    } catch (err: any) {
      // 428 → captcha required / wrong; force captcha on
      if (err instanceof ApiError && err.status === 428) {
        setCaptcha({ ...EMPTY_CAPTCHA, required: true });
        setError(err.message || "请输入图形验证码");
      } else {
        // any failure may have just bumped the counter — re-probe
        try {
          const qs = email ? `?email=${encodeURIComponent(email)}` : "";
          const probe = await apiFetch<{ required: boolean }>(`/auth/captcha/required${qs}`, {
            skipAuth: true,
          });
          if (probe.required) setCaptcha({ ...EMPTY_CAPTCHA, required: true });
        } catch {
          /* ignore */
        }
        setError(err?.message || "登录失败");
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="grid min-h-screen lg:grid-cols-2">
      <section className="relative hidden flex-col justify-between overflow-hidden p-12 lg:flex">
        <div className="absolute inset-0 bg-gradient-to-br from-pink-200/70 via-rose-100/60 to-orange-100/70" />
        <div className="absolute -left-24 top-20 h-96 w-96 rounded-full bg-gradient-to-br from-pink-300/60 to-rose-200/40 blur-3xl" />
        <div className="absolute -right-20 bottom-10 h-96 w-96 rounded-full bg-gradient-to-br from-orange-300/50 to-amber-200/40 blur-3xl" />
        <div className="relative">
          <Link href="/" className="flex items-center gap-2">
            <span className="flex h-9 w-9 items-center justify-center rounded-2xl bg-gradient-to-br from-pink-500 via-rose-400 to-orange-300 text-white shadow-md">
              ✦
            </span>
            <span className="text-lg font-semibold gradient-text">拾忆</span>
          </Link>
        </div>
        <div className="relative max-w-md">
          <h1 className="text-4xl font-semibold leading-tight tracking-tight text-rose-900">
            把回忆里
            <br />
            那个人，
            <span className="gradient-text">留在身边</span>
          </h1>
          <p className="mt-4 text-sm text-rose-900/70">
            上传你们的对话与素材，让 AI 学会 ta 的口吻、记忆与温度，随时陪你说说话。
          </p>
          <ul className="mt-8 space-y-3 text-sm text-rose-900/80">
            <li className="flex items-center gap-2">
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-white/70 text-rose-500">♡</span>
              Persona + Relationship Memory
            </li>
            <li className="flex items-center gap-2">
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-white/70 text-rose-500">♡</span>
              GraphRAG 检索 · Evidence 可见
            </li>
            <li className="flex items-center gap-2">
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-white/70 text-rose-500">♡</span>
              你来纠偏，ta 越来越像
            </li>
          </ul>
        </div>
        <p className="relative text-xs text-rose-900/50">© 拾忆 · 私密、温柔、可控</p>
      </section>

      <section className="flex items-center justify-center px-6 py-16">
        <div className="glass-card w-full max-w-md p-8">
          <h2 className="text-2xl font-semibold tracking-tight">欢迎回来</h2>
          <p className="mt-1 text-sm text-muted-foreground">登录继续你的角色对话</p>

          <form onSubmit={onSubmit} className="mt-6 space-y-4">
            <div>
              <Label htmlFor="email">邮箱</Label>
              <Input
                id="email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
              />
            </div>
            <div>
              <Label htmlFor="password">密码</Label>
              <Input
                id="password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
              />
            </div>
            <CaptchaField required={captcha.required} value={captcha} onChange={setCaptcha} />
            {error && (
              <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{error}</p>
            )}
            <Button type="submit" className="h-11 w-full rounded-full text-sm" disabled={loading}>
              {loading ? "登录中…" : "登录"}
            </Button>
          </form>

          <p className="mt-6 text-center text-xs text-muted-foreground">
            账号由管理员创建，如需开通请联系管理员。
          </p>
        </div>
      </section>
    </main>
  );
}
