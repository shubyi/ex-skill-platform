"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch, ASSET_BASE } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Button } from "@/components/ui/button";

interface VoiceInfo {
  has_voice: boolean;
  meta: {
    size?: number;
    mime?: string;
    filename?: string;
    ext?: string;
  };
}

const ACCEPT = "audio/*,.wav,.mp3,.m4a,.flac,.ogg,.opus";

function fmtSize(n?: number): string {
  if (!n) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export default function CharacterVoicePage({ params }: { params: { id: string } }) {
  const { id } = params;
  const [info, setInfo] = useState<VoiceInfo | null>(null);
  const [uploading, setUploading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [recording, setRecording] = useState(false);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);

  const load = async () => {
    try {
      const res = await apiFetch<VoiceInfo>(`/characters/${id}/voice`);
      setInfo(res);
    } catch (e: any) {
      setErr(e?.message || "加载失败");
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  const upload = async (file: Blob, filename: string) => {
    setErr(null);
    setMsg(null);
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", file, filename);
      await apiFetch(`/characters/${id}/voice`, { method: "POST", body: fd });
      setMsg("已上传，下次回复将使用这段音色");
      setPreviewUrl(null);
      await load();
    } catch (e: any) {
      setErr(e?.message || "上传失败");
    } finally {
      setUploading(false);
    }
  };

  const onPick = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setPreviewUrl(URL.createObjectURL(f));
    await upload(f, f.name);
  };

  const removeVoice = async () => {
    if (!confirm("确定删除当前音色？删除后会回退到默认嗓音。")) return;
    try {
      await apiFetch(`/characters/${id}/voice`, { method: "DELETE" });
      setPreviewUrl(null);
      await load();
    } catch (e: any) {
      setErr(e?.message || "删除失败");
    }
  };

  const startRecording = async () => {
    setErr(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      chunksRef.current = [];
      rec.ondataavailable = (ev) => ev.data.size > 0 && chunksRef.current.push(ev.data);
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: rec.mimeType || "audio/webm" });
        const ext = (rec.mimeType || "").includes("mp4") ? "m4a" : "webm";
        // Try wav-ish naming so server accepts; many platforms record webm/opus.
        // Server validates by suffix — webm not in allowlist, fall back to .opus.
        const safeExt = ext === "m4a" ? "m4a" : "opus";
        setPreviewUrl(URL.createObjectURL(blob));
        await upload(blob, `voice-recording.${safeExt}`);
      };
      rec.start();
      recorderRef.current = rec;
      setRecording(true);
    } catch (e: any) {
      setErr("浏览器麦克风权限被拒绝：" + (e?.message || ""));
    }
  };

  const stopRecording = () => {
    recorderRef.current?.stop();
    setRecording(false);
  };

  return (
    <div className="space-y-4">
      <div className="flex items-baseline justify-between">
        <h2 className="text-lg font-semibold tracking-tight">角色音色</h2>
        <p className="text-xs text-muted-foreground">
          上传 5–30 秒清晰的语音样本，TTS 将克隆这段声音用作角色回复
        </p>
      </div>

      <div className="glass-card p-5">
        <div className="mb-3 flex items-center gap-2">
          <span className="text-base">🎤</span>
          <h3 className="text-sm font-semibold tracking-tight">参考音频</h3>
          {info?.has_voice && (
            <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-medium text-emerald-700">
              已设置
            </span>
          )}
          {info && !info.has_voice && (
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-700">
              未设置
            </span>
          )}
        </div>

        <ul className="mb-4 ml-4 list-disc space-y-0.5 text-xs text-muted-foreground">
          <li>建议时长 5–30 秒，纯人声，无明显背景噪音</li>
          <li>支持 wav / mp3 / m4a / flac / ogg / opus，单文件 ≤ 10MB</li>
          <li>每个角色只保留一份；重新上传会覆盖旧的</li>
          <li>删除后会回退到 TTS 默认嗓音</li>
        </ul>

        {info?.has_voice && (
          <div className="mb-3 rounded-xl bg-rose-50/50 px-3 py-2 text-xs">
            <div className="flex items-center gap-2">
              <span>📄</span>
              <span className="font-medium">{info.meta.filename || "voice"}</span>
              <span className="text-muted-foreground">{fmtSize(info.meta.size)}</span>
              <span className="ml-auto text-muted-foreground">{info.meta.mime}</span>
            </div>
          </div>
        )}

        {previewUrl && (
          <div className="mb-3">
            <p className="mb-1 text-xs text-muted-foreground">本次上传预览：</p>
            <audio src={previewUrl} controls className="w-full" />
          </div>
        )}

        <input
          ref={fileRef}
          type="file"
          accept={ACCEPT}
          hidden
          onChange={onPick}
        />

        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => fileRef.current?.click()} disabled={uploading || recording}>
            📂 选择文件
          </Button>
          {!recording ? (
            <Button variant="outline" onClick={startRecording} disabled={uploading}>
              🎙 录制
            </Button>
          ) : (
            <Button variant="destructive" onClick={stopRecording}>
              ⏹ 停止录制
            </Button>
          )}
          {info?.has_voice && (
            <Button
              variant="ghost"
              className="text-rose-600 hover:bg-rose-50"
              onClick={removeVoice}
            >
              删除当前音色
            </Button>
          )}
          {uploading && <span className="text-xs text-muted-foreground">上传中…</span>}
        </div>

        {(err || msg) && (
          <p
            className={`mt-3 rounded-xl px-3 py-2 text-sm ${
              err ? "bg-rose-50 text-rose-600" : "bg-emerald-50 text-emerald-700"
            }`}
          >
            {err || msg}
          </p>
        )}
      </div>

      <p className="text-center text-[11px] text-muted-foreground">
        TTS 在每条回复底部点 🔊 触发；按调用付费，缓存后再次播放免费。
      </p>
    </div>
  );
}
