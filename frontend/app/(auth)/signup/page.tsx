import Link from "next/link";

export default function SignupDisabledPage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-gradient-to-br from-orange-100 via-pink-50 to-rose-100 px-6">
      <div className="glass-card w-full max-w-md p-10 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">注册已关闭</h1>
        <p className="mt-3 text-sm text-muted-foreground">
          本平台为邀请制，账号由管理员统一开通。如需使用请联系管理员。
        </p>
        <Link
          href="/login"
          className="mt-8 inline-flex h-10 items-center justify-center rounded-full bg-gradient-to-r from-rose-500 to-orange-400 px-6 text-sm font-medium text-white shadow-md transition hover:opacity-90"
        >
          返回登录
        </Link>
      </div>
    </main>
  );
}
