"use client";

import React from "react";
import { motion } from "framer-motion";
import { Quote } from "lucide-react";

const testimonials = [
  {
    text: "PixelForge transformed our online presence. The free website was a game-changer for our small business budget.",
    author: "Jane Doe",
    role: "CEO, Apex Logistics",
  },
  {
    text: "Their social media management has consistently increased our engagement by 40% month over month.",
    author: "John Smith",
    role: "Founder, Lumina Cafe",
  },
];

const Testimonials = () => {
  return (
    <section className="py-24 bg-black">
      <div className="container mx-auto px-6">
        <div className="grid md:grid-cols-2 gap-8">
          {testimonials.map((t, index) => (
            <motion.div
              key={index}
              initial={{ opacity: 0, y: 20 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              className="p-12 bg-white/5 rounded-lg border border-white/10 relative shadow-2xl hover:border-primary/40 transition-all group"
            >
              <Quote className="absolute top-10 right-10 text-primary/10 group-hover:text-primary/30 transition-colors w-16 h-16" />
              <p className="text-xl md:text-2xl text-white/80 font-medium mb-10 relative z-10 leading-relaxed italic">
                "{t.text}"
              </p>
              <div>
                <h4 className="text-lg font-bold text-white">{t.author}</h4>
                <p className="text-sm text-primary font-bold uppercase tracking-widest">{t.role}</p>
              </div>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  );
};

export default Testimonials;
