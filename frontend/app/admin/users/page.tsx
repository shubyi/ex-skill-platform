"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";

interface AdminUser {
  id: string;
  email: string | null;
  display_name: string | null;
  status: string;
  role: string;
  plan: string;
  credits_remaining: number;
  credits_total: number;
  created_at: string | null;
}

interface ListResponse {
  total: number;
  limit: number;
  offset: number;
  items: AdminUser[];
}

export default function AdminUsersPage() {
  const [data, setData] = useState<ListResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [editing, setEditing] = useState<AdminUser | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = q ? `?q=${encodeURIComponent(q)}` : "";
      const res = await apiFetch<ListResponse>(`/admin/users${qs}`);
      setData(res);
    } catch (err: any) {
      setError(err?.message || "加载失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && load()}
          placeholder="按邮箱或昵称搜索"
          className="max-w-xs"
        />
        <Button variant="outline" onClick={load} disabled={loading}>
          {loading ? "加载中…" : "搜索"}
        </Button>
        <div className="flex-1" />
        <Button onClick={() => setShowCreate(true)}>+ 新建用户</Button>
      </div>

      {error && (
        <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{error}</p>
      )}

      <div className="overflow-hidden rounded-2xl border border-white/60 bg-white/70 shadow-sm backdrop-blur">
        <table className="w-full text-sm">
          <thead className="bg-white/80 text-left text-xs uppercase tracking-wide text-muted-foreground">
            <tr>
              <th className="px-4 py-3">邮箱 / 昵称</th>
              <th className="px-4 py-3">角色</th>
              <th className="px-4 py-3">套餐</th>
              <th className="px-4 py-3">状态</th>
              <th className="px-4 py-3">Credits</th>
              <th className="px-4 py-3">创建时间</th>
              <th className="px-4 py-3 text-right">操作</th>
            </tr>
          </thead>
          <tbody>
            {data?.items.map((u) => (
              <tr key={u.id} className="border-t border-white/60">
                <td className="px-4 py-3">
                  <div className="font-medium">{u.email || "(no email)"}</div>
                  <div className="text-xs text-muted-foreground">{u.display_name}</div>
                </td>
                <td className="px-4 py-3">
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs ${
                      u.role === "admin"
                        ? "bg-rose-100 text-rose-700"
                        : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {u.role}
                  </span>
                </td>
                <td className="px-4 py-3">{u.plan}</td>
                <td className="px-4 py-3">
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs ${
                      u.status === "active"
                        ? "bg-emerald-100 text-emerald-700"
                        : "bg-amber-100 text-amber-700"
                    }`}
                  >
                    {u.status}
                  </span>
                </td>
                <td className="px-4 py-3">
                  {u.credits_remaining} / {u.credits_total}
                </td>
                <td className="px-4 py-3 text-xs text-muted-foreground">
                  {u.created_at ? new Date(u.created_at).toLocaleString() : "-"}
                </td>
                <td className="px-4 py-3 text-right">
                  <Button size="sm" variant="ghost" onClick={() => setEditing(u)}>
                    编辑
                  </Button>
                </td>
              </tr>
            ))}
            {data && data.items.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-muted-foreground">
                  暂无用户
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {data && (
        <p className="text-right text-xs text-muted-foreground">共 {data.total} 个用户</p>
      )}

      {showCreate && (
        <CreateUserDialog
          onClose={() => setShowCreate(false)}
          onCreated={() => {
            setShowCreate(false);
            load();
          }}
        />
      )}

      {editing && (
        <EditUserDialog
          user={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            load();
          }}
        />
      )}
    </section>
  );
}

function Modal({ children, onClose }: { children: React.ReactNode; onClose: () => void }) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        {children}
      </div>
    </div>
  );
}

function CreateUserDialog({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [role, setRole] = useState("user");
  const [plan, setPlan] = useState("free");
  const [credits, setCredits] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await apiFetch("/admin/users", {
        method: "POST",
        body: {
          email,
          password,
          display_name: displayName || undefined,
          role,
          plan,
          initial_credits: credits ? Number(credits) : undefined,
        },
      });
      onCreated();
    } catch (err: any) {
      setError(err?.message || "创建失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal onClose={onClose}>
      <h3 className="text-lg font-semibold">新建用户</h3>
      <form onSubmit={submit} className="mt-4 space-y-3">
        <div>
          <Label>邮箱</Label>
          <Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div>
          <Label>初始密码</Label>
          <Input
            type="text"
            required
            minLength={6}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="至少 6 位，告知用户首次登录后修改"
            autoComplete="new-password"
            name="admin-create-user-password"
            data-lpignore="true"
            data-1p-ignore="true"
          />
        </div>
        <div>
          <Label>昵称（可选）</Label>
          <Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label>角色</Label>
            <select
              className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
              value={role}
              onChange={(e) => setRole(e.target.value)}
            >
              <option value="user">user</option>
              <option value="admin">admin</option>
            </select>
          </div>
          <div>
            <Label>套餐</Label>
            <Input value={plan} onChange={(e) => setPlan(e.target.value)} />
          </div>
        </div>
        <div>
          <Label>初始 credits（留空使用默认）</Label>
          <Input
            type="number"
            min={0}
            value={credits}
            onChange={(e) => setCredits(e.target.value)}
          />
        </div>
        {error && (
          <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{error}</p>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button type="submit" disabled={submitting}>
            {submitting ? "创建中…" : "创建"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function EditUserDialog({
  user,
  onClose,
  onSaved,
}: {
  user: AdminUser;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [role, setRole] = useState(user.role);
  const [plan, setPlan] = useState(user.plan);
  const [statusVal, setStatusVal] = useState(user.status);
  const [password, setPassword] = useState("");
  const [creditsDelta, setCreditsDelta] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const body: any = {};
      if (role !== user.role) body.role = role;
      if (plan !== user.plan) body.plan = plan;
      if (statusVal !== user.status) body.status = statusVal;
      if (password) body.password = password;
      if (creditsDelta) body.credits_delta = Number(creditsDelta);
      await apiFetch(`/admin/users/${user.id}`, { method: "PATCH", body });
      onSaved();
    } catch (err: any) {
      setError(err?.message || "保存失败");
    } finally {
      setSubmitting(false);
    }
  };

  const disable = async () => {
    if (!confirm(`确认禁用 ${user.email}？`)) return;
    try {
      await apiFetch(`/admin/users/${user.id}`, { method: "DELETE" });
      onSaved();
    } catch (err: any) {
      setError(err?.message || "禁用失败");
    }
  };

  return (
    <Modal onClose={onClose}>
      <h3 className="text-lg font-semibold">编辑用户</h3>
      <p className="mt-1 text-sm text-muted-foreground">{user.email}</p>
      <form onSubmit={submit} className="mt-4 space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label>角色</Label>
            <select
              className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
              value={role}
              onChange={(e) => setRole(e.target.value)}
            >
              <option value="user">user</option>
              <option value="admin">admin</option>
            </select>
          </div>
          <div>
            <Label>套餐</Label>
            <Input value={plan} onChange={(e) => setPlan(e.target.value)} />
          </div>
        </div>
        <div>
          <Label>状态</Label>
          <select
            className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
            value={statusVal}
            onChange={(e) => setStatusVal(e.target.value)}
          >
            <option value="active">active</option>
            <option value="disabled">disabled</option>
            <option value="deleted">deleted</option>
          </select>
        </div>
        <div>
          <Label>重置密码（可选）</Label>
          <Input
            type="text"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="留空则不修改"
            autoComplete="new-password"
            name="admin-reset-password"
            data-lpignore="true"
            data-1p-ignore="true"
          />
        </div>
        <div>
          <Label>调整 credits（正数充值，负数扣减）</Label>
          <Input
            type="number"
            value={creditsDelta}
            onChange={(e) => setCreditsDelta(e.target.value)}
            placeholder={`当前 ${user.credits_remaining}`}
          />
        </div>
        {error && (
          <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{error}</p>
        )}
        <div className="flex justify-between pt-2">
          <Button
            type="button"
            variant="ghost"
            className="text-rose-600 hover:bg-rose-50"
            onClick={disable}
          >
            禁用账号
          </Button>
          <div className="flex gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              取消
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? "保存中…" : "保存"}
            </Button>
          </div>
        </div>
      </form>
    </Modal>
  );
}
