"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Dashboard } from "@/components/Dashboard";
import { LoginView } from "@/components/LoginView";

export default function HomePage() {
  const [user, setUser] = useState<string | null>(null);
  const [checking, setChecking] = useState(true);

  useEffect(() => {
    api
      .me()
      .then((res) => setUser(res.username))
      .catch(() => setUser(null))
      .finally(() => setChecking(false));
  }, []);

  if (checking) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950 text-sm text-slate-400">
        Connecting to local dashboard API...
      </div>
    );
  }

  if (!user) {
    return <LoginView onSuccess={(u) => setUser(u)} />;
  }

  return <Dashboard username={user} onLogout={() => setUser(null)} />;
}
