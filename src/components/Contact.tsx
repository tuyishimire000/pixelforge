"use client";

import React, { useState } from "react";
import { motion } from "framer-motion";
import { Send, Phone as WhatsApp, Loader2, CheckCircle } from "lucide-react";
import axios from "axios";

const Contact = () => {
  const [formData, setFormData] = useState({
    name: "",
    phone: "",
    businessName: "",
    message: "",
  });
  const [loading, setLoading] = useState(false);
  const [success, setSuccess] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      await axios.post("/api/contact", formData);
      setSuccess(true);
      setFormData({ name: "", phone: "", businessName: "", message: "" });
      setTimeout(() => setSuccess(false), 5000);
    } catch (err) {
      console.error("Failed to send message");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section id="contact" className="py-24 bg-black">
      <div className="container mx-auto px-6">
        <div className="grid lg:grid-cols-2 gap-20">
          <div>
            <h2 className="text-4xl md:text-6xl font-bold text-white mb-8 tracking-tighter leading-tight">
              Let's build <br /> something <span className="text-primary italic underline decoration-primary/30">extraordinary.</span>
            </h2>
            <p className="text-white/40 text-lg mb-12 max-w-md font-medium">
              Ready to take your business to the next level? Reach out today for a 
              consultation and get started on your free website.
            </p>
            
            <div className="space-y-6">
              <a 
                href="https://wa.me/250000000" 
                target="_blank"
                className="inline-flex items-center gap-4 px-10 py-4 bg-[#25D366] text-white font-bold rounded-lg hover:opacity-90 transition-all shadow-2xl shadow-[#25D366]/10"
              >
                <WhatsApp />
                Chat on WhatsApp
              </a>
            </div>
          </div>

          <motion.div
            initial={{ opacity: 0, scale: 0.95 }}
            whileInView={{ opacity: 1, scale: 1 }}
            viewport={{ once: true }}
            className="p-10 bg-white/5 rounded-lg border border-white/10 shadow-2xl"
          >
            {success ? (
              <div className="py-20 text-center">
                <div className="w-20 h-20 bg-primary/10 rounded-full flex items-center justify-center mx-auto mb-6 text-primary">
                  <CheckCircle size={40} />
                </div>
                <h3 className="text-2xl font-bold text-white mb-2">Message Sent!</h3>
                <p className="text-white/40">We'll get back to you shortly.</p>
              </div>
            ) : (
              <form onSubmit={handleSubmit} className="space-y-6">
                <div className="grid md:grid-cols-2 gap-6">
                  <div className="space-y-2">
                    <label className="text-xs font-black text-white/40 ml-2 uppercase tracking-widest">Name</label>
                    <input 
                      type="text" 
                      required
                      value={formData.name}
                      onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                      placeholder="John Doe"
                      className="w-full bg-white/5 border border-white/10 rounded-lg px-6 py-4 text-white focus:border-primary focus:ring-1 focus:ring-primary outline-none transition-all placeholder:text-white/20"
                    />
                  </div>
                  <div className="space-y-2">
                    <label className="text-xs font-black text-white/40 ml-2 uppercase tracking-widest">Phone</label>
                    <input 
                      type="text" 
                      required
                      value={formData.phone}
                      onChange={(e) => setFormData({ ...formData, phone: e.target.value })}
                      placeholder="+250 000 000"
                      className="w-full bg-white/5 border border-white/10 rounded-lg px-6 py-4 text-white focus:border-primary focus:ring-1 focus:ring-primary outline-none transition-all placeholder:text-white/20"
                    />
                  </div>
                </div>
                
                <div className="space-y-2">
                  <label className="text-xs font-black text-white/40 ml-2 uppercase tracking-widest">Business Name</label>
                  <input 
                    type="text" 
                    required
                    value={formData.businessName}
                    onChange={(e) => setFormData({ ...formData, businessName: e.target.value })}
                    placeholder="Your Company Ltd"
                    className="w-full bg-white/5 border border-white/10 rounded-lg px-6 py-4 text-white focus:border-primary focus:ring-1 focus:ring-primary outline-none transition-all placeholder:text-white/20"
                  />
                </div>

                <div className="space-y-2">
                  <label className="text-xs font-black text-white/40 ml-2 uppercase tracking-widest">Message</label>
                  <textarea 
                    rows={4}
                    required
                    value={formData.message}
                    onChange={(e) => setFormData({ ...formData, message: e.target.value })}
                    placeholder="Tell us about your project..."
                    className="w-full bg-white/5 border border-white/10 rounded-lg px-6 py-4 text-white focus:border-primary focus:ring-1 focus:ring-primary outline-none transition-all resize-none placeholder:text-white/20"
                  />
                </div>

                <button 
                  disabled={loading}
                  className="w-full py-5 bg-primary text-white font-black rounded-lg flex items-center justify-center gap-3 hover:bg-accent transition-all transform hover:scale-[1.01] shadow-2xl shadow-primary/20 disabled:opacity-50"
                >
                  {loading ? <Loader2 className="animate-spin" /> : <>Send Message <Send size={18} /></>}
                </button>
              </form>
            )}
          </motion.div>
        </div>
      </div>
    </section>
  );
};

export default Contact;
