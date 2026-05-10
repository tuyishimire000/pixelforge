"use client";

import React, { useState } from "react";
import { motion } from "framer-motion";
import { Check, ShieldCheck, Zap, Rocket, Loader2 } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";

const plans = [
  {
    id: "STARTER",
    name: "Starter",
    price: 25000,
    icon: <ShieldCheck className="w-8 h-8 text-accent" />,
    features: ["Website maintenance", "Hosting & security", "Minor updates"],
  },
  {
    id: "GROWTH",
    name: "Growth",
    price: 50000,
    icon: <Zap className="w-8 h-8 text-accent" />,
    features: ["Everything in Starter", "Social media management", "Basic marketing"],
  },
  {
    id: "PRO",
    name: "Pro",
    price: 100000,
    icon: <Rocket className="w-8 h-8 text-accent" />,
    features: ["Everything in Growth", "Content creation", "Advanced marketing"],
  },
];

const SubscribePageContent = () => {
  const searchParams = useSearchParams();
  const planParam = searchParams.get("plan");

  const [selectedPlan, setSelectedPlan] = useState("GROWTH");
  const [billingCycle, setBillingCycle] = useState("MONTHLY");
  const [phone, setPhone] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (planParam && ["STARTER", "GROWTH", "PRO"].includes(planParam.toUpperCase())) {
      setSelectedPlan(planParam.toUpperCase());
    }
  }, [planParam]);

  const calculateTotal = () => {
    const plan = plans.find((p) => p.id === selectedPlan);
    if (!plan) return 0;
    const base = plan.price;
    return billingCycle === "QUARTERLY" ? base * 3 * 0.9 : base; // 10% discount for quarterly
  };

  const handleSubscribe = async () => {
    if (!phone) {
      setError("Phone number is required for payment");
      return;
    }
    
    setError("");
    setLoading(true);

    try {
      const response = await fetch("/api/subscribe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          plan: selectedPlan,
          billingCycle,
          phone,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        if (response.status === 401) {
          const currentPath = window.location.pathname + window.location.search;
          window.location.href = `/login?redirect=${encodeURIComponent(currentPath)}`;
          return;
        }
        throw new Error(data.error || "Failed to initiate subscription");
      }

      // Success! In a real app, redirect to Paypack URL
      alert(`Subscription initiated! Redirecting to: ${data.paymentUrl}`);
      // window.location.href = data.paymentUrl;
      
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-black pt-32 pb-20">
      <div className="container mx-auto px-6">
        <div className="text-center mb-16">
          <h1 className="text-4xl md:text-6xl font-bold text-white mb-6 tracking-tighter">
            Choose Your <span className="text-primary italic underline decoration-primary/30">Path.</span>
          </h1>
          <p className="text-white/40 max-w-xl mx-auto font-medium">
            Select the plan that aligns with your business goals. All plans include 
            our free website development offer.
          </p>
        </div>

        {/* Billing Toggle */}
        <div className="flex justify-center mb-16">
          <div className="bg-white/5 border border-white/10 p-1.5 rounded-lg flex gap-2 shadow-2xl">
            <button
              onClick={() => setBillingCycle("MONTHLY")}
              className={`px-8 py-3 rounded-lg font-black transition-all ${
                billingCycle === "MONTHLY" ? "bg-primary text-white shadow-lg" : "text-white hover:bg-white/5"
              }`}
            >
              Monthly
            </button>
            <button
              onClick={() => setBillingCycle("QUARTERLY")}
              className={`px-8 py-3 rounded-lg font-black transition-all relative ${
                billingCycle === "QUARTERLY" ? "bg-primary text-white shadow-lg" : "text-white hover:bg-white/5"
              }`}
            >
              Quarterly
              <span className="absolute -top-3 -right-3 bg-white text-primary text-[10px] px-2 py-1 rounded-full font-black shadow-lg">
                -10%
              </span>
            </button>
          </div>
        </div>

        <div className="grid lg:grid-cols-3 gap-8 mb-16">
          {plans.map((plan) => (
            <motion.div
              key={plan.id}
              onClick={() => setSelectedPlan(plan.id)}
              className={`cursor-pointer p-10 rounded-lg border-2 transition-all ${
                selectedPlan === plan.id
                  ? "bg-primary/5 border-primary shadow-2xl shadow-primary/10 z-10 text-white scale-[1.02]"
                  : "bg-white/5 border-white/10 hover:border-white/20 text-white"
              }`}
            >
              <div className="mb-8 p-4 bg-primary/10 w-fit rounded-lg">{React.cloneElement(plan.icon as React.ReactElement, { className: "w-8 h-8 text-primary" })}</div>
              <h3 className="text-2xl font-bold mb-2">{plan.name}</h3>
              <div className="flex items-baseline gap-1 mb-6">
                <span className="text-4xl font-bold">
                  {(billingCycle === "QUARTERLY" ? plan.price * 0.9 : plan.price).toLocaleString()}
                </span>
                <span className="text-white/40 text-sm">RWF / month</span>
              </div>
              <ul className="space-y-4 mb-10">
                {plan.features.map((f, i) => (
                  <li key={i} className="flex items-center gap-3 text-sm text-white/70">
                    <Check size={16} className="text-primary" /> {f}
                  </li>
                ))}
              </ul>
              <div className={`w-6 h-6 rounded-full border-2 flex items-center justify-center ${
                selectedPlan === plan.id ? "border-primary bg-primary" : "border-white/20"
              }`}>
                {selectedPlan === plan.id && <div className="w-2.5 h-2.5 bg-white rounded-full" />}
              </div>
            </motion.div>
          ))}
        </div>

        <div className="max-w-md mx-auto p-8 bg-white/5 border border-white/10 rounded-lg text-center shadow-2xl">
          <div className="mb-6">
            <p className="text-white/40 text-xs uppercase tracking-widest mb-1 font-black">Total Due Now</p>
            <h2 className="text-5xl font-black text-white">{calculateTotal().toLocaleString()} <span className="text-xl">RWF</span></h2>
          </div>

          <div className="mb-6 text-left">
            <label className="block text-[10px] font-black uppercase tracking-widest text-white/40 mb-2">Phone Number (MTN/Airtel)</label>
            <input 
              type="text" 
              placeholder="078XXXXXXX"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              className="w-full bg-white/5 border border-white/10 rounded-lg px-4 py-3 text-white outline-none focus:border-primary transition-all"
            />
            {error && <p className="mt-2 text-xs text-red-500 font-bold">{error}</p>}
          </div>

          <button 
            onClick={handleSubscribe}
            disabled={loading}
            className="w-full py-5 bg-primary text-white font-black rounded-lg hover:bg-accent transition-all transform hover:scale-[1.01] shadow-xl shadow-primary/20 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {loading ? "Processing..." : "Proceed to Payment"}
          </button>
          <p className="mt-4 text-[10px] text-white/30 font-black uppercase tracking-[0.2em]">
            Secure checkout powered by Paypack
          </p>
        </div>
      </div>
    </div>
  );
};

const SubscribePage = () => {
  return (
    <Suspense fallback={<div className="min-h-screen bg-black flex items-center justify-center"><Loader2 className="animate-spin text-primary" /></div>}>
      <SubscribePageContent />
    </Suspense>
  );
};

export default SubscribePage;
