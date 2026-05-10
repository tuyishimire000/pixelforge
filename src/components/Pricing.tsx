"use client";

import React from "react";
import { motion } from "framer-motion";
import { Check } from "lucide-react";
import Link from "next/link";

const plans = [
  {
    name: "Starter",
    price: "25,000",
    description: "Perfect for small businesses starting out.",
    features: [
      "Website maintenance",
      "Hosting & security",
      "Minor updates",
      "Standard support",
    ],
    cta: "Start with Starter",
    highlight: false,
  },
  {
    name: "Growth",
    price: "50,000",
    description: "For businesses ready to scale their presence.",
    features: [
      "Website maintenance",
      "Social media management",
      "Basic online marketing",
      "Priority support",
    ],
    cta: "Scale with Growth",
    highlight: true,
  },
  {
    name: "Pro",
    price: "100,000",
    description: "The full digital suite for leaders.",
    features: [
      "Website maintenance",
      "Social media management",
      "Advanced marketing",
      "Content creation",
      "24/7 Priority support",
    ],
    cta: "Go Pro Now",
    highlight: false,
  },
];

const Pricing = () => {
  return (
    <section id="pricing" className="py-24 bg-black">
      <div className="container mx-auto px-6">
        <div className="text-center mb-16">
          <h2 className="text-3xl md:text-5xl font-bold text-white mb-6">Subscription Plans</h2>
          <p className="text-primary max-w-2xl mx-auto mb-10 font-bold uppercase tracking-widest text-sm">
            Everything you need, nothing you don't.
          </p>
          <div className="inline-block p-4 bg-primary/10 rounded-lg border border-primary/20">
            <p className="text-primary font-bold text-sm uppercase tracking-widest">
              ✨ Website is FREE when you subscribe for at least 3 months
            </p>
          </div>
        </div>

        <div className="grid lg:grid-cols-3 gap-8">
          {plans.map((plan, index) => (
            <motion.div
              key={index}
              initial={{ opacity: 0, scale: 0.95 }}
              whileInView={{ opacity: 1, scale: 1 }}
              transition={{ delay: index * 0.1 }}
              viewport={{ once: true }}
              className={`relative flex flex-col p-8 rounded-lg border transition-all ${
                plan.highlight 
                ? "bg-primary/5 border-primary shadow-2xl shadow-primary/10 z-10" 
                : "bg-white/5 border-white/10"
              }`}
            >
              {plan.highlight && (
                <div className="absolute -top-4 left-1/2 -translate-x-1/2 bg-primary text-white text-[10px] font-black uppercase px-4 py-1.5 rounded-full">
                  Most Popular
                </div>
              )}
              
              <div className="mb-8 text-white">
                <h3 className={`text-xl font-bold mb-2`}>{plan.name}</h3>
                <div className="flex items-baseline gap-1 mb-4">
                  <span className={`text-4xl font-bold`}>{plan.price}</span>
                  <span className={`text-sm text-white/60`}>RWF / month</span>
                </div>
                <p className={`text-sm text-white/40`}>{plan.description}</p>
              </div>

              <div className="flex-grow space-y-4 mb-10">
                {plan.features.map((feature, i) => (
                  <div key={i} className="flex items-center gap-3">
                    <Check size={18} className="text-primary shrink-0" />
                    <span className={`text-sm text-white/80`}>{feature}</span>
                  </div>
                ))}
              </div>

              <Link href={`/subscribe?plan=${plan.name.toUpperCase()}`} className="w-full">
                <button 
                  className={`w-full py-4 rounded-lg font-bold transition-all transform hover:scale-[1.02] ${
                    plan.highlight
                    ? "bg-primary text-white hover:bg-accent shadow-lg shadow-primary/20"
                    : "bg-white/10 text-white hover:bg-white/20 border border-white/10"
                  }`}
                >
                  {plan.cta}
                </button>
              </Link>
            </motion.div>
          ))}
        </div>

        <div className="mt-16 text-center text-white/40 text-sm font-medium">
          <p>* Commitment required for the "Free Website" offer. Contact us for full terms.</p>
        </div>
      </div>
    </section>
  );
};

export default Pricing;
