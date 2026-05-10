"use client";

import React, { useState, useEffect } from "react";
import { motion } from "framer-motion";
import { LayoutDashboard, CreditCard, Send, Clock, CheckCircle, Plus, LogOut, Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import axios from "axios";
import Logo from "@/components/Logo";

const Dashboard = () => {
  const [activeTab, setActiveTab] = useState("overview");
  const [requests, setRequests] = useState<any[]>([]);
  const [user, setUser] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [newRequest, setNewRequest] = useState({ type: "WEBSITE_UPDATE", description: "" });
  const router = useRouter();

  useEffect(() => {
    fetchProfile();
    fetchRequests();
  }, []);

  const fetchProfile = async () => {
    try {
      const res = await axios.get("/api/user/profile");
      setUser(res.data);
    } catch (err) {
      console.error("Failed to fetch profile");
    }
  };

  const fetchRequests = async () => {
    try {
      const res = await axios.get("/api/requests");
      setRequests(res.data);
    } catch (err) {
      console.error("Failed to fetch requests");
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = async () => {
    try {
      await axios.post("/api/auth/logout");
      router.push("/login");
    } catch (err) {
      console.error("Logout failed");
    }
  };

  const handleSubmitRequest = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      await axios.post("/api/requests", newRequest);
      setNewRequest({ type: "Website Update", description: "" });
      await fetchRequests();
      setActiveTab("overview");
    } catch (err) {
      console.error("Submission failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-background flex text-foreground">
      {/* Sidebar */}
      <aside className="w-72 bg-card border-r border-border flex flex-col p-8 hidden md:flex shadow-2xl">
        <div className="mb-12">
          <Link href="/" className="text-foreground">
            <Logo width={140} height={35} />
          </Link>
        </div>

        <nav className="flex-grow space-y-2">
          <button
            onClick={() => setActiveTab("overview")}
            className={`w-full flex items-center gap-4 px-6 py-4 rounded-lg transition-all ${
              activeTab === "overview" ? "bg-primary text-white shadow-lg shadow-primary/20" : "text-muted hover:bg-white/5 hover:text-foreground"
            }`}
          >
            <LayoutDashboard size={20} /> Overview
          </button>
          <button
            onClick={() => setActiveTab("requests")}
            className={`w-full flex items-center gap-4 px-6 py-4 rounded-lg transition-all ${
              activeTab === "requests" ? "bg-primary text-white shadow-lg shadow-primary/20" : "text-muted hover:bg-white/5 hover:text-foreground"
            }`}
          >
            <Send size={20} /> My Requests
          </button>
          <button
            onClick={() => setActiveTab("billing")}
            className={`w-full flex items-center gap-4 px-6 py-4 rounded-lg transition-all ${
              activeTab === "billing" ? "bg-primary text-white shadow-lg shadow-primary/20" : "text-muted hover:bg-white/5 hover:text-foreground"
            }`}
          >
            <CreditCard size={20} /> Billing
          </button>
        </nav>

        <button 
          onClick={handleLogout}
          className="flex items-center gap-4 px-6 py-4 text-red-400 hover:bg-red-500/10 rounded-lg transition-all font-bold"
        >
          <LogOut size={20} /> Logout
        </button>
      </aside>

      {/* Main Content */}
      <main className="flex-grow p-8 md:p-14 overflow-y-auto">
        <header className="mb-12 flex justify-between items-center">
          <div>
            <h1 className="text-3xl font-bold text-foreground mb-2 tracking-tight">Hello, {user?.name || "User"}</h1>
            <p className="text-muted font-medium">Welcome back to your business portal.</p>
          </div>
          <div className="flex items-center gap-4">

            <button 
              onClick={() => setActiveTab("requests")}
              className="flex items-center gap-2 px-6 py-3 bg-primary text-white font-bold rounded-lg hover:bg-accent transition-all shadow-xl shadow-primary/20"
            >
              <Plus size={18} /> New Request
            </button>
          </div>
        </header>

        {activeTab === "overview" && (
          <div className="space-y-8">
            {/* Status Cards */}
            <div className="grid md:grid-cols-3 gap-6">
              <div className="p-8 bg-card border border-border rounded-lg shadow-2xl text-foreground">
                <p className="text-[10px] font-black text-primary uppercase tracking-[0.2em] mb-4">Subscription</p>
                <h3 className="text-2xl font-bold mb-1">{user?.subscription?.plan || "No Active Plan"}</h3>
                <span className={`${user?.subscription?.status === 'ACTIVE' ? 'text-emerald-400' : 'text-amber-400'} text-sm font-bold flex items-center gap-2`}>
                  <CheckCircle size={14} /> {user?.subscription?.status || "INACTIVE"}
                </span>
              </div>
              <div className="p-8 bg-card border border-border rounded-lg shadow-2xl text-foreground">
                <p className="text-[10px] font-black text-primary uppercase tracking-[0.2em] mb-4">Billing Cycle</p>
                <h3 className="text-2xl font-bold mb-1">{user?.subscription?.billingCycle || "N/A"}</h3>
                <p className="text-muted text-sm font-medium">
                  {user?.subscription?.status === 'ACTIVE' ? "Automated billing enabled" : "Payment pending"}
                </p>
              </div>
              <div className="p-8 bg-card border border-border rounded-lg shadow-2xl text-foreground">
                <p className="text-[10px] font-black text-primary uppercase tracking-[0.2em] mb-4">Pending Requests</p>
                <h3 className="text-2xl font-bold mb-1">{requests.filter(r => r.status === "PENDING").length} Requests</h3>
                <p className="text-muted text-sm font-medium">Estimated completion: 2 days</p>
              </div>
            </div>

            {/* Recent Requests Table */}
            <div className="p-8 bg-card border border-border rounded-lg shadow-2xl text-foreground">
              <h3 className="text-xl font-bold mb-8">Recent Requests</h3>
              <div className="overflow-x-auto">
                {loading ? (
                  <div className="py-20 flex justify-center">
                    <Loader2 className="animate-spin text-primary" size={32} />
                  </div>
                ) : requests.length > 0 ? (
                  <table className="w-full text-left">
                    <thead>
                      <tr className="text-muted text-[10px] font-black uppercase tracking-[0.2em] border-b border-border">
                        <th className="pb-4">Type</th>
                        <th className="pb-4">Date</th>
                        <th className="pb-4">Status</th>
                        <th className="pb-4">Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {requests.map((req) => (
                        <tr key={req.id} className="border-b border-border last:border-0 hover:bg-background transition-colors">
                          <td className="py-6 font-bold">{req.type}</td>
                          <td className="py-6 text-muted font-medium">
                            {new Date(req.createdAt).toLocaleDateString()}
                          </td>
                          <td className="py-6">
                            <span className={`px-4 py-1.5 rounded-full text-xs font-black ${
                              req.status === "COMPLETED" ? "bg-emerald-500/10 text-emerald-400" : "bg-amber-500/10 text-amber-400"
                            }`}>
                              {req.status}
                            </span>
                          </td>
                          <td className="py-6">
                            <button className="text-primary font-black text-[10px] uppercase tracking-[0.2em] hover:underline transition-all">View Details</button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <div className="py-20 text-center">
                    <p className="text-muted font-medium">No requests found.</p>
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {activeTab === "requests" && (
           <div className="p-8 bg-card border border-border rounded-lg shadow-2xl text-foreground">
              <h3 className="text-xl font-bold mb-8">Submit a New Request</h3>
              <form onSubmit={handleSubmitRequest} className="space-y-6 max-w-2xl">
                <div className="space-y-2">
                  <label className="text-[10px] font-black text-primary uppercase tracking-[0.2em] ml-2">Request Type</label>
                  <select 
                    value={newRequest.type}
                    onChange={(e) => setNewRequest({ ...newRequest, type: e.target.value })}
                    className="w-full bg-background border border-border rounded-lg px-6 py-4 text-foreground focus:border-primary focus:ring-1 focus:ring-primary outline-none transition-all appearance-none font-medium"
                  >
                    <option value="WEBSITE_UPDATE">Website Update</option>
                    <option value="SOCIAL_MEDIA">Social Media Change</option>
                    <option value="SUPPORT">General Support</option>
                  </select>
                </div>
                <div className="space-y-2">
                  <label className="text-[10px] font-black text-primary uppercase tracking-[0.2em] ml-2">Description</label>
                  <textarea 
                    rows={6}
                    value={newRequest.description}
                    onChange={(e) => setNewRequest({ ...newRequest, description: e.target.value })}
                    required
                    placeholder="Describe exactly what you need..."
                    className="w-full bg-background border border-border rounded-lg px-6 py-4 text-foreground focus:border-primary focus:ring-1 focus:ring-primary outline-none transition-all resize-none font-medium placeholder:text-muted"
                  />
                </div>
                <button 
                  disabled={submitting}
                  className="px-10 py-4 bg-primary text-white font-black rounded-lg hover:bg-accent transition-all shadow-xl shadow-primary/20 disabled:opacity-50"
                >
                  {submitting ? <Loader2 className="animate-spin" /> : "Submit Request"}
                </button>
              </form>
           </div>
        )}
      </main>
    </div>
  );
};

export default Dashboard;
