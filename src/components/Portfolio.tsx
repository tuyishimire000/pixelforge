"use client";

import React from "react";
import { motion } from "framer-motion";
import Image from "next/image";

const projects = [
  {
    title: "Apex Logistics",
    category: "Corporate Website",
    description: "A high-performance logistics dashboard and public site.",
    image: "/project1.jpg", // Placeholders
  },
  {
    title: "Lumina Cafe",
    category: "E-commerce",
    description: "Sleek ordering system for a premium coffee brand.",
    image: "/project2.jpg",
  },
  {
    title: "Vortex Tech",
    category: "SaaS Platform",
    description: "Modern landing page for an AI-driven tech startup.",
    image: "/project3.jpg",
  },
];

const Portfolio = () => {
  return (
    <section id="portfolio" className="py-24 bg-secondary">
      <div className="container mx-auto px-6">
        <div className="flex flex-col md:flex-row justify-between items-end mb-16 gap-8">
          <div className="max-w-2xl text-black">
            <h2 className="text-3xl md:text-5xl font-bold mb-6">Our Portfolio</h2>
            <p className="text-black/60 font-medium">
              We take pride in delivering premium digital experiences that drive results.
            </p>
          </div>
          <button className="px-8 py-3 bg-primary text-white font-medium rounded-lg hover:bg-accent transition-all">
            See All Work
          </button>
        </div>

        <div className="grid md:grid-cols-3 gap-8">
          {projects.map((project, index) => (
            <motion.div
              key={index}
              initial={{ opacity: 0, y: 30 }}
              whileInView={{ opacity: 1, y: 0 }}
              transition={{ delay: index * 0.1 }}
              viewport={{ once: true }}
              className="group cursor-pointer"
            >
              <div className="relative aspect-[4/3] rounded-lg bg-white border border-primary/10 overflow-hidden mb-6 shadow-sm hover:shadow-xl transition-all">
                <div className="absolute inset-0 bg-gradient-to-t from-primary/90 via-transparent to-transparent opacity-0 group-hover:opacity-100 transition-opacity z-10 flex items-end p-8">
                  <p className="text-white font-medium">{project.description}</p>
                </div>
                {/* Image Placeholder */}
                <div className="w-full h-full bg-primary/5 flex items-center justify-center">
                   <span className="text-primary/10 font-bold text-4xl">PROJECT</span>
                </div>
              </div>
              <h3 className="text-xl font-bold text-black mb-1 group-hover:text-primary transition-colors">
                {project.title}
              </h3>
              <p className="text-sm text-primary font-black uppercase tracking-widest">
                {project.category}
              </p>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  );
};

export default Portfolio;
