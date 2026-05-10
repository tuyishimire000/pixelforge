"use client";

import React, { useState, useEffect } from "react";
import { Users, CreditCard, MessageSquare, CheckCircle, Clock, Search, Loader2, LogOut } from "lucide-react";
import axios from "axios";
import { useRouter } from "next/navigation";
import DataCollectionPanel from "@/components/admin/DataCollectionPanel";

const AdminPanel = () => {
  const [activeTab, setActiveTab] = useState("requests");
  const [requests, setRequests] = useState<any[]>([]);
  const [subscriptions, setSubscriptions] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const router = useRouter();

  useEffect(() => {
    fetchData();
  }, [activeTab]);

  const fetchData = async () => {
    setLoading(true);
    try {
      if (activeTab === "requests") {
        const res = await axios.get("/api/admin/requests");
        setRequests(res.data);
      } else if (activeTab === "subscriptions") {
        const res = await axios.get("/api/admin/subscriptions");
        setSubscriptions(res.data);
      }
    } catch (err) {
      console.error("Failed to fetch admin data");
    } finally {
      setLoading(false);
    }
  };

  const handleStatusUpdate = async (requestId: string, status: string) => {
    try {
      await axios.patch("/api/admin/requests", { requestId, status });
      await fetchData();
    } catch (err) {
      console.error("Status update failed");
    }
  };

  const handleSubscriptionStatusUpdate = async (subscriptionId: string, status: string) => {
    try {
      await axios.patch("/api/admin/subscriptions", { subscriptionId, status });
      await fetchData();
    } catch (err) {
      console.error("Subscription status update failed");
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

  const filteredRequests = requests.filter(req => 
    req.user.name.toLowerCase().includes(search.toLowerCase()) || 
    req.user.businessName.toLowerCase().includes(search.toLowerCase()) ||
    req.type.toLowerCase().includes(search.toLowerCase())
  );

  const filteredSubscriptions = subscriptions.filter(sub => 
    sub.user.name.toLowerCase().includes(search.toLowerCase()) || 
    sub.user.businessName.toLowerCase().includes(search.toLowerCase()) ||
    sub.plan.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="min-h-screen bg-background p-8 md:p-14 text-foreground transition-colors duration-300">
      <header className="mb-12 flex flex-col md:flex-row justify-between items-start md:items-center gap-6">
        <div>
          <h1 className="text-3xl font-bold text-foreground mb-2 tracking-tight">Admin Control Center</h1>
          <p className="text-muted font-medium">Overseeing PixelForge operations & client requests.</p>
        </div>
        <div className="flex items-center gap-4 w-full md:w-auto">

          <div className="relative w-full md:w-64 lg:w-96">
            <Search className="absolute left-4 top-1/2 -translate-y-1/2 text-muted w-4 h-4" />
            <input 
              type="text" 
              placeholder="Search users, requests or plans..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full bg-card border border-border rounded-lg pl-12 pr-6 py-3 text-sm text-foreground focus:border-primary focus:ring-1 focus:ring-primary outline-none transition-all shadow-2xl placeholder:text-muted"
            />
          </div>
          <button 
            onClick={handleLogout}
            className="flex items-center gap-2 px-6 py-3 bg-red-500/10 text-red-500 font-bold rounded-lg hover:bg-red-500/20 transition-all shadow-xl"
          >
            <LogOut size={18} /> Logout
          </button>
        </div>
      </header>

      {/* Tabs */}
      <div className="flex gap-4 mb-12 border-b border-border pb-1">
        <button 
          onClick={() => setActiveTab("requests")}
          className={`px-6 py-3 font-bold text-sm transition-all relative ${
            activeTab === "requests" ? "text-primary" : "text-muted hover:text-foreground"
          }`}
        >
          Requests
          {activeTab === "requests" && <div className="absolute bottom-0 left-0 w-full h-0.5 bg-primary" />}
        </button>
        <button 
          onClick={() => setActiveTab("subscriptions")}
          className={`px-6 py-3 font-bold text-sm transition-all relative ${
            activeTab === "subscriptions" ? "text-primary" : "text-muted hover:text-foreground"
          }`}
        >
          Subscriptions
          {activeTab === "subscriptions" && <div className="absolute bottom-0 left-0 w-full h-0.5 bg-primary" />}
        </button>
        <button 
          onClick={() => setActiveTab("data-collection")}
          className={`px-6 py-3 font-bold text-sm transition-all relative ${
            activeTab === "data-collection" ? "text-primary" : "text-muted hover:text-foreground"
          }`}
        >
          Data Collection
          {activeTab === "data-collection" && <div className="absolute bottom-0 left-0 w-full h-0.5 bg-primary" />}
        </button>
      </div>

      {activeTab === "requests" && (
        <div className="grid gap-6">
          {loading ? (
            <div className="py-20 flex justify-center">
              <Loader2 className="animate-spin text-primary" size={40} />
            </div>
          ) : filteredRequests.length > 0 ? (
            filteredRequests.map((req) => (
              <div key={req.id} className="p-8 bg-card border border-border rounded-lg flex flex-col md:flex-row justify-between items-center gap-6 shadow-2xl">
                <div className="flex items-center gap-6 text-foreground">
                  <div className="w-14 h-14 bg-primary/10 rounded-lg flex items-center justify-center text-primary">
                     <MessageSquare size={24} />
                  </div>
                  <div>
                    <h3 className="text-xl font-bold mb-1 tracking-tight">{req.user.name} <span className="text-muted text-sm font-medium ml-2">({req.user.businessName})</span></h3>
                    <p className="text-muted text-xs font-black uppercase tracking-widest">{req.type} | {new Date(req.createdAt).toLocaleString()}</p>
                  </div>
                </div>
                <div className="flex items-center gap-4">
                   <select 
                     value={req.status}
                     onChange={(e) => handleStatusUpdate(req.id, e.target.value)}
                     className="bg-background border border-border text-foreground text-xs font-bold rounded-lg px-4 py-2.5 outline-none focus:border-primary transition-all appearance-none"
                   >
                     <option value="PENDING">Pending</option>
                     <option value="IN_PROGRESS">In Progress</option>
                     <option value="COMPLETED">Completed</option>
                   </select>
                </div>
              </div>
            ))
          ) : (
            <div className="py-20 text-center text-muted font-medium">
              No requests found.
            </div>
          )
}
        </div>
      )}

      {activeTab === "subscriptions" && (
        <div className="grid gap-6">
          {loading ? (
            <div className="py-20 flex justify-center">
              <Loader2 className="animate-spin text-primary" size={40} />
            </div>
          ) : filteredSubscriptions.length > 0 ? (
            filteredSubscriptions.map((sub) => (
              <div key={sub.id} className="p-8 bg-card border border-border rounded-lg flex flex-col md:flex-row justify-between items-center gap-6 shadow-2xl">
                <div className="flex items-center gap-6 text-foreground">
                  <div className="w-14 h-14 bg-primary/10 rounded-lg flex items-center justify-center text-primary">
                     <CreditCard size={24} />
                  </div>
                  <div>
                    <h3 className="text-xl font-bold mb-1 tracking-tight">{sub.user.name} <span className="text-muted text-sm font-medium ml-2">({sub.user.businessName})</span></h3>
                    <p className="text-muted text-xs font-black uppercase tracking-widest">{sub.plan} Plan | {sub.billingCycle}</p>
                  </div>
                </div>
                <div className="flex items-center gap-4">
                   <div className={`px-4 py-2 rounded-lg text-xs font-black uppercase tracking-widest ${
                     sub.status === "ACTIVE" ? "bg-green-500/10 text-green-500" : "bg-yellow-500/10 text-yellow-500"
                   }`}>
                     {sub.status}
                   </div>
                   <select 
                     value={sub.status}
                     onChange={(e) => handleSubscriptionStatusUpdate(sub.id, e.target.value)}
                     className="bg-background border border-border text-foreground text-xs font-bold rounded-lg px-4 py-2.5 outline-none focus:border-primary transition-all appearance-none"
                   >
                     <option value="INACTIVE">Inactive (Pending)</option>
                     <option value="ACTIVE">Active</option>
                   </select>
                </div>
              </div>
            ))
          ) : (
            <div className="py-20 text-center text-muted font-medium">
              No subscriptions found.
            </div>
          )}
        </div>
      )}

      {activeTab === "data-collection" && (
        <DataCollectionPanel />
      )}
    </div>
  );
};

export default AdminPanel;
