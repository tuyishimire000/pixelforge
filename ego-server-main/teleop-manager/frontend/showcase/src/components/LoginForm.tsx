"use client";

import { useState, FormEvent } from "react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";

export default function LoginForm() {
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);

    try {
      const res = await fetch("/api/auth", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code }),
      });

      const data = await res.json();

      if (data.ok) {
        window.location.href = "/";
      } else {
        setError(data.error || "Something went wrong");
      }
    } catch {
      setError("Something went wrong");
    } finally {
      setLoading(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-4">
      <Input
        type="text"
        value={code}
        onChange={(e) => setCode(e.target.value)}
        placeholder="Enter your access code"
        className="font-mono"
        autoComplete="off"
        disabled={loading}
      />
      <Button
        type="submit"
        variant="highlight"
        className="w-full"
        disabled={loading || !code.trim()}
      >
        {loading ? "..." : "Continue"}
      </Button>
      {error && (
        <p className="text-[12px] text-destructive text-center">{error}</p>
      )}
    </form>
  );
}
