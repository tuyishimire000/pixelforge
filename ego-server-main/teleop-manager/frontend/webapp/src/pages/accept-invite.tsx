// Accept invitation page: validate token and create account with glass card styling.

import { useState, useEffect, type FormEvent } from "react";
import { Navigate, useParams, useNavigate, Link } from "react-router-dom";
import { useAuth } from "@/providers/auth-provider";
import { useValidateInvite, useAcceptInvite } from "@/lib/api/invitations";
import { ApiError } from "@/lib/api-client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Loader2 } from "lucide-react";
import { VerletLogo } from "@/components/verlet-logo";

export default function AcceptInvitePage() {
  const { token } = useParams<{ token: string }>();
  const { isAuthenticated, isLoading: authLoading, loginWithTokens } = useAuth();
  const navigate = useNavigate();

  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  const { data: inviteData, isLoading: validateLoading, error: validateError } = useValidateInvite(token || "");
  const acceptInviteMutation = useAcceptInvite();

  // Already authenticated -- redirect to dashboard
  if (!authLoading && isAuthenticated) {
    return <Navigate to="/" replace />;
  }

  // Invalid token or error validating
  if (validateError) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background px-4">
        <Card className="w-full max-w-sm backdrop-blur-[var(--glass-blur)] bg-glass border-border shadow-lg">
          <CardHeader className="text-center pb-2">
            <CardTitle className="text-2xl font-serif tracking-tight">
              Invalid Invitation
            </CardTitle>
          </CardHeader>
          <CardContent className="text-center">
            <p className="text-sm text-muted-foreground mb-4">
              This invitation link is invalid or has expired.
            </p>
            <Link to="/login">
              <Button variant="highlight" className="w-full">
                Go to Login
              </Button>
            </Link>
          </CardContent>
        </Card>
      </div>
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);

    if (!token || !inviteData) {
      setError("Invalid invitation");
      return;
    }

    if (password !== confirmPassword) {
      setError("Passwords do not match");
      return;
    }

    try {
      const response = await acceptInviteMutation.mutateAsync({
        token,
        display_name: displayName,
        password,
      });

      // Auto-login with returned tokens
      await loginWithTokens(response.access_token, response.refresh_token);
      navigate("/", { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("An unexpected error occurred. Please try again.");
      }
    }
  }

  if (validateLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background px-4">
        <Card className="w-full max-w-sm backdrop-blur-[var(--glass-blur)] bg-glass border-border shadow-lg">
          <CardContent className="flex items-center justify-center p-8">
            <Loader2 className="size-8 animate-spin" />
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4">
      <Card className="w-full max-w-sm backdrop-blur-[var(--glass-blur)] bg-glass border-border shadow-lg">
        <CardHeader className="text-center pb-2">
          <div className="flex justify-center mb-3">
            <VerletLogo className="size-12" />
          </div>
          <CardTitle className="text-2xl font-serif tracking-tight">
            Accept Invitation
          </CardTitle>
          <p className="text-sm text-muted-foreground mt-1">
            Join Teleop Manager as a {inviteData?.role}
          </p>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="flex flex-col gap-4">
            <div className="flex flex-col gap-2">
              <Label htmlFor="email">Email</Label>
              <Input
                id="email"
                type="email"
                value={inviteData?.email || ""}
                disabled
                className="bg-muted"
              />
            </div>

            <div className="flex flex-col gap-2">
              <Label htmlFor="displayName">Full Name</Label>
              <Input
                id="displayName"
                type="text"
                placeholder="Enter your full name"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                required
                autoFocus
              />
            </div>

            <div className="flex flex-col gap-2">
              <Label htmlFor="password">Password</Label>
              <Input
                id="password"
                type="password"
                placeholder="Create a password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                minLength={8}
              />
            </div>

            <div className="flex flex-col gap-2">
              <Label htmlFor="confirmPassword">Confirm Password</Label>
              <Input
                id="confirmPassword"
                type="password"
                placeholder="Confirm your password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                required
                minLength={8}
              />
            </div>

            {error && (
              <p className="text-sm text-destructive bg-destructive-soft rounded-md px-3 py-2">
                {error}
              </p>
            )}

            <Button
              type="submit"
              variant="highlight"
              className="w-full mt-1"
              disabled={acceptInviteMutation.isPending}
            >
              {acceptInviteMutation.isPending ? (
                <>
                  <Loader2 className="size-4 animate-spin" />
                  Creating account...
                </>
              ) : (
                "Create Account"
              )}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}