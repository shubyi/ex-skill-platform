"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { Input, Label } from "@/components/ui/input";

type CaptchaPayload = { captcha_id: string; image: string; expires_in: number };

export type CaptchaState = {
  required: boolean;
  captchaId: string | null;
  answer: string;
};

export function CaptchaField({
  required,
  value,
  onChange,
}: {
  required: boolean;
  value: CaptchaState;
  onChange: (next: CaptchaState) => void;
}) {
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [image, setImage] = useState<string | null>(null);

  const refresh = async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await apiFetch<CaptchaPayload>("/auth/captcha", { skipAuth: true });
      setImage(res.image);
      onChange({ required: true, captchaId: res.captcha_id, answer: "" });
    } catch (e: any) {
      setErr(e?.message || "验证码加载失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (required && !value.captchaId) {
      void refresh();
    }
    if (!required) {
      setImage(null);
    }
  }, [required]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!required) return null;

  return (
    <div>
      <Label htmlFor="captcha">验证码</Label>
      <div className="mt-1 flex items-center gap-3">
        <Input
          id="captcha"
          autoComplete="one-time-code"
          required
          value={value.answer}
          onChange={(e) =>
            onChange({ required: true, captchaId: value.captchaId, answer: e.target.value })
          }
          placeholder="输入图片中的字符"
          maxLength={6}
        />
        <button
          type="button"
          onClick={refresh}
          disabled={loading}
          className="flex h-10 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-pink-200 bg-pink-50/40 px-2"
          title="点击刷新"
        >
          {image ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={image} alt="captcha" className="h-9" />
          ) : (
            <span className="text-xs text-muted-foreground">{loading ? "加载…" : "刷新"}</span>
          )}
        </button>
      </div>
      {err && <p className="mt-1 text-xs text-rose-600">{err}</p>}
      <p className="mt-1 text-[11px] text-muted-foreground">
        点击图片可刷新；不区分大小写。
      </p>
    </div>
  );
}
