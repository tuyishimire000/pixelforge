"use client";

import React from "react";
import { motion } from "framer-motion";
import { CreditCard, Laptop, TrendingUp } from "lucide-react";

const steps = [
  {
    icon: <CreditCard className="w-10 h-10 text-accent" />,
    title: "Choose a Plan",
    description: "Select the subscription level that fits your business needs. No upfront development fees.",
  },
  {
    icon: <Laptop className="w-10 h-10 text-accent" />,
    title: "We Build for Free",
    description: "Commit to 3+ months and our experts will design and build your custom website at no extra cost.",
  },
  {
    icon: <TrendingUp className="w-10 h-10 text-accent" />,
    title: "Grow & Manage",
    description: "We handle maintenance, social media, and marketing while you focus on running your business.",
  },
];

const HowItWorks = () => {
  return (
    <section id="how-it-works" className="py-24 bg-secondary border-y border-primary/5">
      <div className="container mx-auto px-6">
        <div className="text-center mb-20">
          <h2 className="text-3xl md:text-5xl font-bold text-black mb-6">How It Works</h2>
          <p className="text-primary max-w-2xl mx-auto font-bold uppercase tracking-widest text-sm">
            Simple. Transparent. Effective.
          </p>
        </div>

        <div className="grid md:grid-cols-3 gap-8">
          {steps.map((step, index) => (
            <motion.div
              key={index}
              initial={{ opacity: 0, y: 20 }}
              whileInView={{ opacity: 1, y: 0 }}
              transition={{ delay: index * 0.2 }}
              viewport={{ once: true }}
              className="relative p-10 bg-white rounded-lg border border-primary/10 hover:border-primary/40 transition-all group shadow-sm hover:shadow-xl"
            >
              <div className="absolute top-6 right-8 text-6xl font-black text-primary/5 group-hover:text-primary/10 transition-colors">
                0{index + 1}
              </div>
              <div className="mb-8 text-primary">{step.icon}</div>
              <h3 className="text-2xl font-bold text-black mb-4">{step.title}</h3>
              <p className="text-black/60 leading-relaxed font-medium">{step.description}</p>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  );
};

export default HowItWorks;
