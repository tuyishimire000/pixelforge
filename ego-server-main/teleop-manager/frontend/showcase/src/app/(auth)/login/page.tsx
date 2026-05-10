import LoginForm from "@/components/LoginForm";

export default function LoginPage() {
  return (
    <div className="fixed inset-0 flex items-center justify-center bg-background">
      <div className="w-full max-w-sm flex flex-col items-center gap-8">
        <img src="/logo.svg" alt="Verlet" className="w-12 h-12" />
        <div className="w-full bg-card backdrop-blur-[var(--glass-blur)] border border-border rounded-xl p-7">
          <div className="flex flex-col gap-6">
            <div className="text-center">
              <h1 className="font-serif text-xl">Welcome</h1>
              <p className="text-[13px] text-muted-foreground mt-1.5">Enter your access code to continue.</p>
            </div>
            <LoginForm />
          </div>
        </div>
      </div>
    </div>
  );
}
