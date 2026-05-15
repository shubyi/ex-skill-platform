"use client";

import { useEffect, useState } from "react";
import { apiFetch, ASSET_BASE } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";

interface BotConfig {
  id: string;
  character_id: string;
  platform: string;
  app_id: string;
  app_secret_preview: string;
  sandbox: boolean;
  enabled: boolean;
  updated_at: string | null;
}

type Platform = "qq_official" | "wechat_clawbot" | "feishu" | "dingtalk";

const PLATFORMS: { id: Platform; label: string; icon: string }[] = [
  { id: "qq_official", label: "QQ 官方", icon: "🐧" },
  { id: "wechat_clawbot", label: "微信 ClawBot", icon: "💚" },
  { id: "feishu", label: "飞书", icon: "🪶" },
  { id: "dingtalk", label: "钉钉", icon: "🔔" },
];

export default function CharacterBotPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const [active, setActive] = useState<Platform>("qq_official");
  const [list, setList] = useState<BotConfig[]>([]);

  const load = async () => {
    try {
      const res = await apiFetch<BotConfig[]>(`/characters/${id}/bot`);
      setList(res);
    } catch {
      /* ignore */
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  const existing = (p: Platform) => list.find((c) => c.platform === p);

  return (
    <div className="space-y-4">
      <div className="flex items-baseline justify-between">
        <h2 className="text-lg font-semibold tracking-tight">机器人接入</h2>
        <p className="text-xs text-muted-foreground">把这个角色接入 IM 私聊</p>
      </div>

      <div className="flex flex-wrap gap-2 rounded-full bg-white/60 p-1 shadow-sm backdrop-blur">
        {PLATFORMS.map((p) => {
          const isActive = active === p.id;
          const cfg = existing(p.id);
          return (
            <button
              key={p.id}
              onClick={() => setActive(p.id)}
              className={`relative flex items-center gap-1.5 rounded-full px-4 py-1.5 text-sm transition ${
                isActive
                  ? "bg-gradient-to-r from-rose-500 to-orange-400 text-white shadow"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              <span>{p.icon}</span>
              <span>{p.label}</span>
              {cfg?.enabled && (
                <span className="ml-1 inline-block h-1.5 w-1.5 rounded-full bg-emerald-400" />
              )}
            </button>
          );
        })}
      </div>

      {active === "qq_official" && (
        <QQConfigCard characterId={id} existing={existing("qq_official")} onSaved={load} />
      )}
      {active === "wechat_clawbot" && (
        <WeChatConfigCard characterId={id} existing={existing("wechat_clawbot")} onSaved={load} />
      )}
      {active === "feishu" && (
        <FeishuConfigCard characterId={id} existing={existing("feishu")} onSaved={load} />
      )}
      {active === "dingtalk" && (
        <DingtalkConfigCard characterId={id} existing={existing("dingtalk")} onSaved={load} />
      )}

      <p className="text-center text-xs text-muted-foreground">
        别人想聊天 → 添加机器人为好友 → 在{" "}
        <a className="text-rose-500 underline" href="/settings/bot">
          设置 → 我的机器人
        </a>{" "}
        生成绑定码 → 私聊机器人发{" "}
        <code className="font-mono">/bind &lt;绑定码&gt;</code>
      </p>
    </div>
  );
}

// =============================================================================
// QQ 官方
// =============================================================================

function QQConfigCard({
  characterId,
  existing,
  onSaved,
}: {
  characterId: string;
  existing: BotConfig | undefined;
  onSaved: () => void;
}) {
  const webhookUrl = `${ASSET_BASE || ""}/api/bot/qq/webhook`;
  return (
    <PlatformConfig
      characterId={characterId}
      platform="qq_official"
      existing={existing}
      onSaved={onSaved}
      icon="🐧"
      title="QQ 官方机器人"
      tutorial={[
        {
          title: "在 QQ 开放平台申请机器人",
          body: (
            <>
              打开{" "}
              <a className="text-rose-600 underline" href="https://q.qq.com" target="_blank" rel="noreferrer">
                q.qq.com
              </a>{" "}
              → 应用管理 → 创建机器人。完成实名后拿到 <strong>AppID</strong> 和 <strong>AppSecret</strong>。
            </>
          ),
        },
        {
          title: "在机器人后台填回调地址",
          body: (
            <>
              开发设置 → 事件订阅 → webhook 地址：
              <CopyBlock text={webhookUrl} />
              勾选 <code className="font-mono">C2C_MESSAGE_CREATE</code>，群聊再勾{" "}
              <code className="font-mono">GROUP_AT_MESSAGE_CREATE</code>。
            </>
          ),
        },
        { title: "下方填 AppID + Secret 保存", body: <>QQ 后台立即握手验证。</> },
      ]}
      warning="⚠️ 私聊（C2C）需在 q.qq.com 后台『机器人能力 → 私域消息』申请。沙箱环境不需要审核。"
      fields={[
        { name: "app_id", label: "AppID", placeholder: "102xxxxxx" },
        { name: "app_secret", label: "AppSecret", type: "password" },
      ]}
      hasSandbox
    />
  );
}

// =============================================================================
// 微信 ClawBot
// =============================================================================

function WeChatConfigCard({
  characterId,
  existing,
  onSaved,
}: {
  characterId: string;
  existing: BotConfig | undefined;
  onSaved: () => void;
}) {
  return (
    <PlatformConfig
      characterId={characterId}
      platform="wechat_clawbot"
      existing={existing}
      onSaved={onSaved}
      icon="💚"
      title="微信 ClawBot"
      tutorial={[
        {
          title: "本地安装 OpenClaw 微信插件",
          body: (
            <>
              在你的 Windows 或 macOS 上跑：
              <CopyBlock text="npx -y @tencent-weixin/openclaw-weixin-cli@latest install" />
              脚本会拉起一个二维码窗口。
            </>
          ),
        },
        {
          title: "用微信扫码登录",
          body: (
            <>
              打开微信 → <strong>设置 → 插件 → ClawBot</strong> → 扫一下二维码确认。
              CLI 会输出 <code className="font-mono">ilink_bot_token</code>。
            </>
          ),
        },
        {
          title: "把 token 粘贴到下方保存",
          body: (
            <>
              "AppID" 填随意标识（如本机微信号）；"AppSecret" 填 <strong>ilink_bot_token</strong>{" "}
              整段。保存后后端会立即开始长轮询拉消息。
            </>
          ),
        },
      ]}
      warning="ℹ️ token 失效时（一般 7-30 天）需要重新跑 CLI 登录，再到这里更新。"
      fields={[
        { name: "app_id", label: "标识（本机微信号 / 自定义）", placeholder: "wxid_xxx" },
        { name: "app_secret", label: "ilink_bot_token", type: "password" },
      ]}
    />
  );
}

// =============================================================================
// 飞书
// =============================================================================

function FeishuConfigCard({
  characterId,
  existing,
  onSaved,
}: {
  characterId: string;
  existing: BotConfig | undefined;
  onSaved: () => void;
}) {
  const webhookUrl = `${ASSET_BASE || ""}/api/bot/feishu/webhook/${existing?.id || "{保存后填入}"}`;
  return (
    <PlatformConfig
      characterId={characterId}
      platform="feishu"
      existing={existing}
      onSaved={onSaved}
      icon="🪶"
      title="飞书 / Lark"
      tutorial={[
        {
          title: "创建自建应用",
          body: (
            <>
              在{" "}
              <a className="text-rose-600 underline" href="https://open.feishu.cn" target="_blank" rel="noreferrer">
                open.feishu.cn
              </a>{" "}
              → 开发者后台 → 创建企业自建应用，拿到 <strong>App ID</strong> 和 <strong>App Secret</strong>。
            </>
          ),
        },
        {
          title: "添加机器人能力 + 权限",
          body: (
            <>
              应用功能 → 机器人 → 添加。然后在 "权限管理"：勾选{" "}
              <code className="font-mono">im:message</code> /{" "}
              <code className="font-mono">im:message.group_at_msg</code> /{" "}
              <code className="font-mono">im:message.p2p_msg</code>。
            </>
          ),
        },
        {
          title: "事件订阅 → 填 webhook（保存后才有 URL）",
          body: (
            <>
              先把下方 App ID/Secret 保存一次，刷新本页拿到下面这个完整 URL，再回飞书后台填：
              <CopyBlock text={webhookUrl} />
              订阅事件 <code className="font-mono">im.message.receive_v1</code>。
            </>
          ),
        },
      ]}
      warning='ℹ️ 加密模式暂未支持，请保持「明文」模式。Verification Token 可选填写到 Secret 后面会自动校验。'
      fields={[
        { name: "app_id", label: "App ID", placeholder: "cli_xxxxxxxx" },
        { name: "app_secret", label: "App Secret", type: "password" },
      ]}
    />
  );
}

// =============================================================================
// 钉钉
// =============================================================================

function DingtalkConfigCard({
  characterId,
  existing,
  onSaved,
}: {
  characterId: string;
  existing: BotConfig | undefined;
  onSaved: () => void;
}) {
  const webhookUrl = `${ASSET_BASE || ""}/api/bot/dingtalk/webhook/${existing?.id || "{保存后填入}"}`;
  return (
    <PlatformConfig
      characterId={characterId}
      platform="dingtalk"
      existing={existing}
      onSaved={onSaved}
      icon="🔔"
      title="钉钉 群机器人 (Outgoing Webhook)"
      tutorial={[
        {
          title: "群里添加自定义机器人",
          body: (
            <>
              群设置 → 智能群助手 → 添加机器人 → 自定义。安全设置选 "<strong>加签</strong>"，复制{" "}
              <strong>secret</strong>。
            </>
          ),
        },
        {
          title: "把 webhook URL 填进钉钉机器人 POST 接收地址",
          body: (
            <>
              先保存下方表单（AppID 随便填一个标识，AppSecret 填刚才复制的 secret），刷新本页拿到下面 URL：
              <CopyBlock text={webhookUrl} />
              把这个粘到钉钉机器人 "POST 地址"。
            </>
          ),
        },
        { title: "在群里 @机器人 说话试试", body: <>钉钉只支持群聊 @ 触发，不支持私聊。</> },
      ]}
      warning="⚠️ 钉钉群机器人是 outgoing webhook 模式：只能在群里 @bot 触发，不能私聊；只能回复文本/markdown，不能发图片回去。"
      fields={[
        { name: "app_id", label: "标识（自定义名）", placeholder: "my-ding-bot" },
        { name: "app_secret", label: "Secret（钉钉群机器人加签 secret）", type: "password" },
      ]}
    />
  );
}

// =============================================================================
// 通用 config 表单
// =============================================================================

interface FieldDef {
  name: "app_id" | "app_secret";
  label: string;
  placeholder?: string;
  type?: string;
}

function PlatformConfig({
  characterId,
  platform,
  existing,
  onSaved,
  icon,
  title,
  tutorial,
  warning,
  fields,
  hasSandbox,
}: {
  characterId: string;
  platform: string;
  existing: BotConfig | undefined;
  onSaved: () => void;
  icon: string;
  title: string;
  tutorial: { title: string; body: React.ReactNode }[];
  warning?: string;
  fields: FieldDef[];
  hasSandbox?: boolean;
}) {
  const [appId, setAppId] = useState(existing?.app_id || "");
  const [appSecret, setAppSecret] = useState("");
  const [sandbox, setSandbox] = useState(existing?.sandbox || false);
  const [enabled, setEnabled] = useState(existing?.enabled ?? true);
  const [loading, setLoading] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setAppId(existing?.app_id || "");
    setSandbox(existing?.sandbox || false);
    setEnabled(existing?.enabled ?? true);
    setAppSecret("");
  }, [existing?.id]);

  const save = async () => {
    setMsg(null);
    setErr(null);
    if (!appId) {
      setErr("AppID 必填");
      return;
    }
    if (!existing && !appSecret) {
      setErr("初次配置需要填 Secret");
      return;
    }
    setLoading(true);
    try {
      await apiFetch(`/characters/${characterId}/bot/${platform}`, {
        method: "PUT",
        body: { app_id: appId, app_secret: appSecret || undefined, sandbox, enabled },
      });
      setMsg("已保存");
      setAppSecret("");
      onSaved();
    } catch (e: any) {
      setErr(e?.message || "保存失败");
    } finally {
      setLoading(false);
    }
  };

  const remove = async () => {
    if (!confirm("确定删除？")) return;
    try {
      await apiFetch(`/characters/${characterId}/bot/${platform}`, { method: "DELETE" });
      onSaved();
    } catch (e: any) {
      setErr(e?.message || "删除失败");
    }
  };

  return (
    <>
      <Tutorial steps={tutorial} warning={warning} />
      <div className="glass-card p-5">
        <div className="mb-3 flex items-center gap-2">
          <span className="text-base">{icon}</span>
          <h3 className="text-sm font-semibold tracking-tight">{title} · 凭证</h3>
          {existing?.enabled && (
            <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-medium text-emerald-700">
              已启用
            </span>
          )}
          {existing && !existing.enabled && (
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-700">
              已停用
            </span>
          )}
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          {fields.map((f) => {
            if (f.name === "app_id") {
              return (
                <div key={f.name}>
                  <Label>{f.label}</Label>
                  <Input
                    value={appId}
                    onChange={(e) => setAppId(e.target.value)}
                    placeholder={f.placeholder}
                    autoComplete="off"
                    name={`bot-app-id-${platform}`}
                  />
                </div>
              );
            }
            return (
              <div key={f.name}>
                <Label>
                  {f.label}
                  {existing && (
                    <span className="ml-2 font-normal text-muted-foreground">
                      当前：<code className="font-mono">{existing.app_secret_preview}</code>
                    </span>
                  )}
                </Label>
                <Input
                  type={f.type || "text"}
                  value={appSecret}
                  onChange={(e) => setAppSecret(e.target.value)}
                  placeholder={existing ? "留空则不变" : f.placeholder || "粘贴 secret"}
                  autoComplete="new-password"
                  name={`bot-secret-${platform}`}
                  data-form-type="other"
                  data-lpignore="true"
                  data-1p-ignore="true"
                />
              </div>
            );
          })}
          <div className="flex items-center gap-4 md:col-span-2">
            {hasSandbox && (
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={sandbox} onChange={(e) => setSandbox(e.target.checked)} />
                沙箱环境
              </label>
            )}
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
              启用
            </label>
          </div>
        </div>

        {(msg || err) && (
          <p
            className={`mt-3 rounded-xl px-3 py-2 text-sm ${
              err ? "bg-rose-50 text-rose-600" : "bg-emerald-50 text-emerald-700"
            }`}
          >
            {err || msg}
          </p>
        )}

        <div className="mt-4 flex justify-end gap-2">
          {existing && (
            <Button variant="ghost" size="sm" onClick={remove} className="text-rose-600 hover:bg-rose-50">
              删除配置
            </Button>
          )}
          <Button onClick={save} disabled={loading}>
            {loading ? "保存中…" : existing ? "更新" : "保存"}
          </Button>
        </div>
      </div>
    </>
  );
}

// =============================================================================
// shared bits
// =============================================================================

function Tutorial({
  steps,
  warning,
}: {
  steps: { title: string; body: React.ReactNode }[];
  warning?: string;
}) {
  return (
    <div className="glass-card p-5">
      <div className="mb-3 flex items-center gap-2">
        <span className="text-base">📘</span>
        <h3 className="text-sm font-semibold tracking-tight">接入教程</h3>
      </div>
      <ol className="space-y-3">
        {steps.map((s, i) => (
          <li key={i} className="flex gap-3">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-rose-500 to-orange-400 text-xs font-semibold text-white shadow">
              {i + 1}
            </span>
            <div className="flex-1 pt-0.5">
              <p className="text-sm font-medium text-foreground">{s.title}</p>
              <div className="mt-1 text-sm leading-relaxed text-foreground/80">{s.body}</div>
            </div>
          </li>
        ))}
      </ol>
      {warning && (
        <p className="mt-3 rounded-xl border border-amber-200/60 bg-amber-50/60 px-3 py-2 text-xs text-amber-800">
          {warning}
        </p>
      )}
    </div>
  );
}

function CopyBlock({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="my-1.5 flex items-center gap-2">
      <code className="flex-1 break-all rounded bg-white/80 px-2 py-1 font-mono text-[11px] text-rose-700">
        {text}
      </code>
      <button
        onClick={() => {
          navigator.clipboard.writeText(text);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        }}
        className="shrink-0 rounded-md border border-border/60 bg-white px-2 py-1 text-[11px] hover:bg-rose-50"
      >
        {copied ? "✓" : "复制"}
      </button>
    </span>
  );
}
