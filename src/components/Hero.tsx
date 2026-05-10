"use client";

import React from "react";
import { motion } from "framer-motion";
import { ArrowRight } from "lucide-react";
import Link from "next/link";

const Hero = () => {
  return (
    <section className="relative min-h-screen flex items-center justify-center overflow-hidden bg-black pt-20">
      {/* Background Gradients */}
      <div className="absolute top-0 left-0 w-full h-full">
        <div className="absolute top-[-10%] left-[-10%] w-[40%] h-[40%] bg-primary/10 rounded-full blur-[120px]" />
        <div className="absolute bottom-[-10%] right-[-10%] w-[40%] h-[40%] bg-primary/5 rounded-full blur-[120px]" />
      </div>

      <div className="container mx-auto px-6 relative z-10 text-center">
        <motion.div
          initial={{ opacity: 0, y: 30 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.8 }}
        >
          <span className="inline-block px-4 py-1.5 mb-6 text-xs font-bold tracking-widest text-primary uppercase bg-primary/10 border border-primary/20">
            Limited Offer: Free Website Setup
          </span>
          <h1 className="text-5xl md:text-8xl font-bold text-white tracking-tighter leading-[1.1] mb-8">
            Get a <span className="text-primary italic">Free</span> Website <br className="hidden md:block" /> for Your Business
          </h1>
          <p className="max-w-2xl mx-auto text-lg md:text-xl text-white/60 mb-12 leading-relaxed">
            Subscribe for 3+ months and we handle everything—from stunning web design to 
            impactful social media management. Grow your brand while we manage the tech.
          </p>
          
          <div className="flex flex-col sm:flex-row items-center justify-center gap-4">
            <Link href="/subscribe?plan=GROWTH">
              <button className="group px-10 py-4 bg-primary text-white font-bold rounded-lg flex items-center gap-2 hover:bg-accent transition-all transform hover:scale-105 shadow-lg shadow-primary/20">
                Get Started
                <ArrowRight size={20} className="group-hover:translate-x-1 transition-transform" />
              </button>
            </Link>
            <Link href="#pricing">
              <button className="px-10 py-4 bg-white/5 text-white font-bold rounded-lg border border-white/10 hover:bg-white/10 transition-all shadow-md">
                View Pricing
              </button>
            </Link>
          </div>
        </motion.div>
      </div>

      {/* Subtle Scroll Indicator */}
      <motion.div
        animate={{ y: [0, 10, 0] }}
        transition={{ duration: 2, repeat: Infinity }}
        className="absolute bottom-10 left-1/2 -translate-x-1/2 w-6 h-10 border-2 border-white/20 rounded-full flex justify-center pt-2"
      >
        <div className="w-1.5 h-1.5 bg-white rounded-full" />
      </motion.div>
    </section>
  );
};

export default Hero;
