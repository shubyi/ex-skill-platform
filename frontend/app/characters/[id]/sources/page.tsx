"use client";

import { useState } from "react";
import { apiFetch, uploadFile } from "@/lib/api";
import { useSources } from "@/lib/queries";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";

type Platform = "wechat" | "qq";

const GUIDES: Record<Platform, { label: string; emoji: string; steps: { title: string; body: string }[]; note?: string }> = {
  qq: {
    label: "QQ（官方零工具）",
    emoji: "🐧",
    steps: [
      {
        title: "① 打开 QQ 电脑版的消息管理器",
        body:
          "电脑端登录 QQ（经典版 / NTQQ 都行）→ 按下 Ctrl + Alt + W 直接打开「消息管理器」。\n或者：主面板左下角设置图标 →「消息管理器」；NTQQ：设置 → 聊天记录 → 消息管理器。",
      },
      {
        title: "② 选好友 → 右键导出 .txt",
        body:
          "在左侧好友 / 群列表里点中目标 → 右键 →「导出消息记录」→ 格式选「.txt 文本文件」→ 选时间范围 → 保存到桌面。\n（.mht 也支持，但 .txt 最干净。）",
      },
      {
        title: "③ 拖到下方「一键导入」",
        body:
          "把刚才存到桌面的 .txt 直接拖到下面那个虚线框里就行——平台会自动识别成 QQ 格式并切成消息。\n文件超过 10MB 时建议先按年份分段；ZIP 打包多文件也支持。",
      },
    ],
    note: "整条路径完全用 QQ 官方功能，不需要装任何第三方工具。手机 QQ 的「聊天记录迁移」是加密的，所以必须先在电脑上登录同一个号，再走消息管理器。",
  },
  wechat: {
    label: "微信（无官方导出）",
    emoji: "💬",
    steps: [
      {
        title: "现状：微信没有官方明文导出",
        body:
          "微信「备份与恢复」产生的是加密 SQLite，「聊天迁移」是端到端加密——官方没有任何把聊天导成 TXT / CSV 的入口。所以下面三条都是变通办法，按你能接受的程度选一条：",
      },
      {
        title: "A. 截图批量上传（最简单 · 不用第三方）",
        body:
          "在手机或 PC 微信里把对话往上滑、连续截图（iOS 长截图 / 安卓滚动截图都行）。然后回到这里 → 下方「上传文件」勾选「使用 MinerU 解析」→ 把图片或 PDF 拖进去，平台会自动 OCR。\n适合：几百条以内的关键对话；不追求 100% 还原。",
      },
      {
        title: "B. 复制粘贴（适合关键片段）",
        body:
          "PC 微信里选中一段对话 → 右键复制 → 回到这里粘到下方「粘贴文本」框。\n适合：只挑代表性的几段对话作为人设种子。",
      },
      {
        title: "C. 第三方解密工具（最完整 · 需自行评估）",
        body:
          "如果想要全部历史明文，目前只能借助开源工具，在你自己电脑上本地跑，**不会经过我们的服务器**：\n• 留痕 / MemoTrace（Windows GUI · github.com/LC044/WeChatMsg）\n• PyWxDump（命令行 · github.com/xaoyaoo/PyWxDump）\n• WechatExporter（github.com/BlueMatthew/WechatExporter）\n导出 TXT / CSV 后再拖到下面「一键导入」。",
      },
    ],
    note: "iPhone 用户需要先用 PC 微信「备份与恢复」拉一份本地副本；不是 root 的安卓机走同一条路。这里只是提供选项 —— 是否使用第三方工具完全由你决定，平台不强制。",
  },
};

export default function SourcesPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const sources = useSources(id);
  const [pasteText, setPasteText] = useState("");
  const [pasteFilename, setPasteFilename] = useState("");
  const [useMineru, setUseMineru] = useState(false);
  const [busy, setBusy] = useState(false);
  const [guide, setGuide] = useState<Platform | null>(null);
  const [importBusy, setImportBusy] = useState(false);
  const [importResult, setImportResult] = useState<{
    platform: string;
    message_count: number;
    speakers: string[];
    notes: string[];
  } | null>(null);
  const [importError, setImportError] = useState<string | null>(null);

  const onImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setImportBusy(true);
    setImportResult(null);
    setImportError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await uploadFile<{
        source_id: string;
        platform: string;
        message_count: number;
        speakers: string[];
        notes: string[];
      }>(`/characters/${id}/sources/import-chat`, fd);
      setImportResult({
        platform: res.platform,
        message_count: res.message_count,
        speakers: res.speakers,
        notes: res.notes,
      });
      sources.refetch();
    } catch (err: any) {
      setImportError(err?.message || "导入失败，请确认文件是 TXT / HTML / CSV / ZIP");
    } finally {
      setImportBusy(false);
      e.target.value = "";
    }
  };

  const onPaste = async () => {
    if (!pasteText.trim()) return;
    setBusy(true);
    try {
      await apiFetch(`/characters/${id}/sources/paste`, {
        method: "POST",
        body: { content: pasteText, filename: pasteFilename || null },
      });
      setPasteText("");
      setPasteFilename("");
      sources.refetch();
    } finally {
      setBusy(false);
    }
  };

  const onUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("use_mineru", useMineru ? "true" : "false");
    setBusy(true);
    try {
      await uploadFile(`/characters/${id}/sources/upload`, fd);
      sources.refetch();
    } finally {
      setBusy(false);
      e.target.value = "";
    }
  };

  const activeGuide = guide ? GUIDES[guide] : null;

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>怎么把聊天记录导出到这里？</CardTitle>
          <p className="mt-1 text-xs text-muted-foreground">
            选一个平台看分步教程；导出后回到这里上传 TXT 即可。
          </p>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap gap-2">
            {(Object.keys(GUIDES) as Platform[]).map((p) => {
              const active = guide === p;
              return (
                <Button
                  key={p}
                  type="button"
                  size="sm"
                  variant={active ? "default" : "outline"}
                  className="rounded-full"
                  onClick={() => setGuide(active ? null : p)}
                >
                  {GUIDES[p].emoji} {GUIDES[p].label}
                </Button>
              );
            })}
          </div>
          {activeGuide && (
            <div className="space-y-3 rounded-2xl bg-pink-50/50 p-4">
              <ol className="space-y-3">
                {activeGuide.steps.map((step) => (
                  <li key={step.title}>
                    <p className="text-sm font-semibold text-rose-700">{step.title}</p>
                    <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-foreground/80">
                      {step.body}
                    </p>
                  </li>
                ))}
              </ol>
              {activeGuide.note && (
                <p className="rounded-xl bg-white/60 px-3 py-2 text-[11px] leading-relaxed text-muted-foreground">
                  ⚠️ {activeGuide.note}
                </p>
              )}
              <p className="text-[11px] text-muted-foreground">
                隐私提示：导出文件只会被你这一个账号读取，可以随时在「设置 → 隐私」里删除原始素材。
              </p>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>一键导入聊天记录</CardTitle>
          <p className="mt-1 text-xs text-muted-foreground">
            把 微信 / QQ 导出的 TXT、HTML、MHT、CSV，或者整包 ZIP 直接拖进来；系统会自动识别格式并切成消息。
          </p>
        </CardHeader>
        <CardContent className="space-y-3">
          <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-pink-200 bg-pink-50/40 px-4 py-8 text-center transition hover:border-pink-300 hover:bg-pink-50/70">
            <span className="text-3xl">📥</span>
            <span className="text-sm font-medium">
              {importBusy ? "解析中…" : "点击或拖拽聊天记录到此处"}
            </span>
            <span className="text-[11px] text-muted-foreground">
              支持 .txt / .html / .htm / .mht / .csv / .zip · 单文件最大 50MB
            </span>
            <input
              type="file"
              accept=".txt,.html,.htm,.mht,.csv,.zip,text/plain,text/html,text/csv,application/zip"
              className="hidden"
              disabled={importBusy}
              onChange={onImport}
            />
          </label>
          {importError && (
            <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">
              {importError}
            </p>
          )}
          {importResult && (
            <div className="rounded-xl bg-emerald-50/70 px-3 py-2 text-sm text-emerald-800">
              <p>
                ✅ 已识别为
                <span className="mx-1 rounded-md bg-white px-1.5 py-0.5 text-xs font-mono">
                  {importResult.platform}
                </span>
                · 解析到 {importResult.message_count} 条消息
              </p>
              {importResult.speakers.length > 0 && (
                <p className="mt-1 text-xs text-emerald-700">
                  发言人：{importResult.speakers.slice(0, 6).join(" / ")}
                  {importResult.speakers.length > 6 && " …"}
                </p>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>粘贴文本</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <Label>文件名（可选）</Label>
          <Input value={pasteFilename} onChange={(e) => setPasteFilename(e.target.value)} />
          <Label>正文</Label>
          <Textarea
            rows={8}
            value={pasteText}
            onChange={(e) => setPasteText(e.target.value)}
            placeholder="把聊天记录、回忆、信件粘贴在这里"
          />
          <div>
            <Button onClick={onPaste} disabled={busy || !pasteText.trim()}>
              提交
            </Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>上传其它素材（PDF / 图片 / 文档）</CardTitle>
          <p className="mt-1 text-xs text-muted-foreground">
            这里只放<span className="font-medium">非聊天</span>的资料：日记 PDF、信件扫描图、Word / Markdown 笔记等。
            聊天记录请用上面的「一键导入」，会自动切成消息。
          </p>
        </CardHeader>
        <CardContent className="space-y-3">
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={useMineru}
              onChange={(e) => setUseMineru(e.target.checked)}
            />
            使用 MinerU 解析（PDF / 图片 OCR）
          </label>
          <Input
            type="file"
            accept=".pdf,.doc,.docx,.md,.txt,.png,.jpg,.jpeg,.webp,.heic,application/pdf,image/*"
            onChange={onUpload}
            disabled={busy}
          />
          <p className="text-[11px] text-muted-foreground">
            支持 PDF / Word / Markdown / 图片；图片或扫描件请勾上 MinerU 走 OCR。
          </p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>已有素材</CardTitle>
        </CardHeader>
        <CardContent>
          {!sources.data || sources.data.length === 0 ? (
            <p className="text-sm text-muted-foreground">暂无</p>
          ) : (
            <ul className="space-y-2">
              {sources.data.map((s) => (
                <li
                  key={s.id}
                  className="flex items-center justify-between rounded-md border border-border p-3 text-sm"
                >
                  <span>
                    {s.original_filename || s.source_type}
                    <span className="ml-2 text-xs text-muted-foreground">
                      {s.mime_type || ""}
                    </span>
                  </span>
                  <span className="rounded-md bg-muted px-2 py-0.5 text-xs">{s.status}</span>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
