"use client";

import { useEffect, useState } from "react";
import { AuthGuard } from "@/components/auth-guard";
import { TopBar } from "@/components/topbar";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { apiFetch } from "@/lib/api";

interface Binding {
  id: string;
  platform: string | null;
  character_id: string | null;
  character_name: string | null;
  external_id: string;
  nickname: string | null;
  created_at: string | null;
}

interface InviteResp {
  token: string;
  expires_at: string;
  instructions: string;
}

const PLATFORM_LABEL: Record<string, string> = {
  qq_official: "QQ",
};

export default function UserBotPage() {
  const [bindings, setBindings] = useState<Binding[]>([]);
  const [invite, setInvite] = useState<InviteResp | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = async () => {
    try {
      const res = await apiFetch<Binding[]>("/me/bot/bindings");
      setBindings(res);
    } catch (e: any) {
      setErr(e?.message || "加载失败");
    }
  };

  useEffect(() => {
    load();
  }, []);

  const generate = async () => {
    setErr(null);
    setLoading(true);
    try {
      const res = await apiFetch<InviteResp>("/me/bot/invite-token", {
        method: "POST",
        body: {},
      });
      setInvite(res);
    } catch (e: any) {
      setErr(e?.message || "生成失败");
    } finally {
      setLoading(false);
    }
  };

  const unbind = async (id: string) => {
    if (!confirm("确认解绑？解绑后该 QQ 不能再继续历史对话。")) return;
    try {
      await apiFetch(`/me/bot/bindings/${id}`, { method: "DELETE" });
      await load();
    } catch (e: any) {
      setErr(e?.message || "解绑失败");
    }
  };

  return (
    <AuthGuard>
      <TopBar />
      <main className="mx-auto max-w-3xl space-y-4 px-4 py-8">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">我的机器人</h1>
          <p className="text-sm text-muted-foreground">
            把 QQ / 微信 绑定到平台账号，就能在 IM 里和角色机器人对话。
          </p>
        </div>

        <div className="glass-card p-5">
          <div className="mb-3 flex items-center gap-2">
            <span className="text-base">📘</span>
            <h3 className="text-sm font-semibold tracking-tight">使用流程</h3>
          </div>
          <ol className="space-y-2.5">
            {[
              {
                t: "确认角色已配机器人",
                b: (
                  <>
                    角色作者要先到角色页{" "}
                    <code className="rounded bg-rose-50 px-1.5 py-0.5 text-[11px] text-rose-700">机器人</code>{" "}
                    tab 配置 QQ AppID/Secret。如果你只想自己的角色，自己去配。
                  </>
                ),
              },
              {
                t: "下方点「生成新绑定码」",
                b: <>10 分钟内有效，单次使用，由你的平台账号签发。</>,
              },
              {
                t: "私聊角色机器人",
                b: (
                  <>
                    在 QQ 加机器人为好友，发送：
                    <code className="ml-1 rounded bg-rose-50 px-1.5 py-0.5 text-[11px] text-rose-700">
                      /bind &lt;绑定码&gt;
                    </code>
                  </>
                ),
              },
              { t: "之后直接说话", b: <>所有对话历史都会同步到网页，credits 走你的账户结算。</> },
            ].map((s, i) => (
              <li key={i} className="flex gap-3">
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-rose-500 to-orange-400 text-[11px] font-semibold text-white shadow">
                  {i + 1}
                </span>
                <div className="flex-1 pt-0.5 text-sm">
                  <p className="font-medium text-foreground">{s.t}</p>
                  <p className="text-foreground/75">{s.b}</p>
                </div>
              </li>
            ))}
          </ol>
        </div>

        <Card>
          <CardHeader>
            <CardTitle>生成绑定码</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {!invite && (
              <>
                <p className="text-xs text-muted-foreground">
                  绑定码 10 分钟内有效，单次使用。生成后私聊任意角色机器人发送：
                  <br />
                  <code className="font-mono">/bind &lt;绑定码&gt;</code>
                </p>
                <Button onClick={generate} disabled={loading} className="rounded-full">
                  {loading ? "生成中…" : "生成新绑定码"}
                </Button>
              </>
            )}
            {invite && (
              <div className="space-y-2 rounded-xl border border-rose-200/60 bg-rose-50/40 p-4">
                <p className="text-sm">复制以下命令到 QQ 机器人对话框：</p>
                <div className="flex items-center gap-2">
                  <code className="flex-1 break-all rounded-md bg-white px-3 py-2 font-mono text-sm text-rose-700 shadow-inner">
                    /bind {invite.token}
                  </code>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      navigator.clipboard.writeText(`/bind ${invite.token}`);
                    }}
                  >
                    复制
                  </Button>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  10 分钟内有效（{new Date(invite.expires_at).toLocaleTimeString()} 过期），单次使用
                </p>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setInvite(null);
                    load();
                  }}
                >
                  关闭
                </Button>
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>已绑定</CardTitle>
          </CardHeader>
          <CardContent>
            {err && (
              <p className="mb-2 rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{err}</p>
            )}
            {bindings.length === 0 && (
              <p className="text-sm text-muted-foreground">还没有绑定任何机器人</p>
            )}
            <ul className="space-y-2">
              {bindings.map((b) => (
                <li
                  key={b.id}
                  className="flex items-center justify-between rounded-xl border border-border/60 bg-white/60 px-3 py-2"
                >
                  <div className="min-w-0">
                    <p className="text-sm font-medium">
                      {PLATFORM_LABEL[b.platform || ""] || b.platform || "?"} ·{" "}
                      {b.character_name || "未知角色"}
                    </p>
                    <p className="truncate font-mono text-[11px] text-muted-foreground">
                      openid {b.external_id.slice(0, 12)}…
                      {b.created_at && (
                        <> · 绑定于 {new Date(b.created_at).toLocaleDateString()}</>
                      )}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="text-rose-600 hover:bg-rose-50"
                    onClick={() => unbind(b.id)}
                  >
                    解绑
                  </Button>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </main>
    </AuthGuard>
  );
}
