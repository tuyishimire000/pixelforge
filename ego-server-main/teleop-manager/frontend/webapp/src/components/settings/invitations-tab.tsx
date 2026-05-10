import { useState } from "react";
import { Plus, RotateCw, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  useInvitations,
  useCreateInvitation,
  useBulkInvite,
  useDeleteInvitation,
  useResendInvitation,
} from "@/lib/api/invitations";
import type { Invitation } from "@/lib/types";

export function InvitationsTab() {
  const [showInviteDialog, setShowInviteDialog] = useState(false);
  const [showBulkDialog, setShowBulkDialog] = useState(false);
  const [deleteInviteId, setDeleteInviteId] = useState<string | null>(null);

  // Single invite state
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<"operator" | "manager" | "admin">("operator");

  // Bulk invite state
  const [bulkEmails, setBulkEmails] = useState("");
  const [bulkRole, setBulkRole] = useState<"operator" | "manager" | "admin">("operator");

  const { data: invitations, isLoading: invitationsLoading } = useInvitations();
  const createInviteMutation = useCreateInvitation();
  const bulkInviteMutation = useBulkInvite();
  const deleteInviteMutation = useDeleteInvitation();
  const resendInviteMutation = useResendInvitation();

  async function handleCreateInvite() {
    try {
      await createInviteMutation.mutateAsync({ email: inviteEmail, role: inviteRole });
      setShowInviteDialog(false);
      setInviteEmail("");
      setInviteRole("operator");
      toast.success("Invitation sent successfully!");
    } catch (error) {
      toast.error("Failed to send invitation");
    }
  }

  async function handleBulkInvite() {
    try {
      const emails = bulkEmails
        .split("\n")
        .map(e => e.trim())
        .filter(e => e.length > 0);

      if (emails.length === 0) {
        toast.error("Please enter at least one email address");
        return;
      }

      await bulkInviteMutation.mutateAsync({ emails, role: bulkRole });
      setShowBulkDialog(false);
      setBulkEmails("");
      setBulkRole("operator");
      toast.success(`Sent ${emails.length} invitations successfully!`);
    } catch (error) {
      toast.error("Failed to send bulk invitations");
    }
  }

  async function handleDeleteInvite(id: string) {
    try {
      await deleteInviteMutation.mutateAsync(id);
      setDeleteInviteId(null);
      toast.success("Invitation deleted successfully");
    } catch (error) {
      toast.error("Failed to delete invitation");
    }
  }

  async function handleResendInvite(id: string) {
    try {
      await resendInviteMutation.mutateAsync(id);
      toast.success("Invitation resent successfully");
    } catch (error) {
      toast.error("Failed to resend invitation");
    }
  }

  function getStatusBadge(invitation: Invitation) {
    const now = new Date();
    const expires = new Date(invitation.expires_at);

    if (invitation.accepted_at) {
      return <Badge variant="chip" className="bg-green-500/20 text-green-600 dark:text-green-400">Accepted</Badge>;
    } else if (expires < now) {
      return <Badge variant="chip" className="bg-destructive/20 text-destructive">Expired</Badge>;
    } else {
      return <Badge variant="chip" className="bg-blue-500/20 text-blue-600 dark:text-blue-400">Pending</Badge>;
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h3 className="text-lg font-semibold">Manage Invitations</h3>
        <div className="flex gap-2">
          <Button onClick={() => setShowInviteDialog(true)} size="sm">
            <Plus className="size-4 mr-2" />
            Invite User
          </Button>
          <Button onClick={() => setShowBulkDialog(true)} variant="outline" size="sm">
            <Plus className="size-4 mr-2" />
            Bulk Invite
          </Button>
        </div>
      </div>

      {invitationsLoading ? (
        <div className="text-center py-8">Loading invitations...</div>
      ) : (
        <div className="border rounded-lg">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Email</TableHead>
                <TableHead>Role</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Invited</TableHead>
                <TableHead>Expires</TableHead>
                <TableHead className="w-[100px]">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {!invitations || invitations.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={6} className="text-center text-muted-foreground py-8">
                    No invitations found
                  </TableCell>
                </TableRow>
              ) : (
                invitations.map((invitation) => (
                  <TableRow key={invitation.id}>
                    <TableCell className="font-medium">{invitation.email}</TableCell>
                    <TableCell className="capitalize">{invitation.role}</TableCell>
                    <TableCell>{getStatusBadge(invitation)}</TableCell>
                    <TableCell>{new Date(invitation.created_at).toLocaleDateString()}</TableCell>
                    <TableCell>{new Date(invitation.expires_at).toLocaleDateString()}</TableCell>
                    <TableCell>
                      {!invitation.accepted_at && (
                        <div className="flex gap-1">
                          <Button
                            size="sm"
                            variant="ghost"
                            title="Resend invitation"
                            onClick={() => handleResendInvite(invitation.id)}
                            disabled={resendInviteMutation.isPending}
                          >
                            <RotateCw className="size-4" />
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            title="Delete invitation"
                            onClick={() => setDeleteInviteId(invitation.id)}
                          >
                            <Trash2 className="size-4" />
                          </Button>
                        </div>
                      )}
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        </div>
      )}

      {/* Single Invite Dialog */}
      <Dialog open={showInviteDialog} onOpenChange={setShowInviteDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Invite User</DialogTitle>
          </DialogHeader>
          <div className="grid gap-4">
            <div className="grid gap-1.5">
              <Label htmlFor="inviteEmail">Email</Label>
              <Input
                id="inviteEmail"
                type="email"
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder="user@example.com"
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="inviteRole">Role</Label>
              <Select value={inviteRole} onValueChange={(value: "operator" | "manager" | "admin") => setInviteRole(value)}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="operator">Operator</SelectItem>
                  <SelectItem value="manager">Manager</SelectItem>
                  <SelectItem value="admin">Admin</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setShowInviteDialog(false)}>
              Cancel
            </Button>
            <Button variant="highlight" onClick={handleCreateInvite} disabled={createInviteMutation.isPending || !inviteEmail}>
              {createInviteMutation.isPending ? "Sending..." : "Send Invitation"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Bulk Invite Dialog */}
      <Dialog open={showBulkDialog} onOpenChange={setShowBulkDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Bulk Invite Users</DialogTitle>
          </DialogHeader>
          <div className="grid gap-4">
            <div className="grid gap-1.5">
              <Label htmlFor="bulkEmails">Email Addresses</Label>
              <Textarea
                id="bulkEmails"
                value={bulkEmails}
                onChange={(e) => setBulkEmails(e.target.value)}
                placeholder="Enter one email per line..."
                rows={6}
              />
              <p className="text-xs text-muted-foreground mt-1">
                Enter one email address per line (max 50)
              </p>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="bulkRole">Role</Label>
              <Select value={bulkRole} onValueChange={(value: "operator" | "manager" | "admin") => setBulkRole(value)}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="operator">Operator</SelectItem>
                  <SelectItem value="manager">Manager</SelectItem>
                  <SelectItem value="admin">Admin</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setShowBulkDialog(false)}>
              Cancel
            </Button>
            <Button variant="highlight" onClick={handleBulkInvite} disabled={bulkInviteMutation.isPending || !bulkEmails.trim()}>
              {bulkInviteMutation.isPending ? "Sending..." : "Send Invitations"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Delete Confirmation */}
      <AlertDialog open={!!deleteInviteId} onOpenChange={() => setDeleteInviteId(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete Invitation</AlertDialogTitle>
            <AlertDialogDescription>
              This will permanently delete the invitation. The user will no longer be able to accept it.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => deleteInviteId && handleDeleteInvite(deleteInviteId)}>
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
