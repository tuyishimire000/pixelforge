import Navbar from "@/components/Navbar";
import Hero from "@/components/Hero";
import HowItWorks from "@/components/HowItWorks";
import Pricing from "@/components/Pricing";
import Portfolio from "@/components/Portfolio";
import Testimonials from "@/components/Testimonials";
import Contact from "@/components/Contact";
import Logo from "@/components/Logo";

export default function Home() {
  return (
    <main className="min-h-screen bg-background text-foreground transition-colors duration-300">
      <Navbar />
      <Hero />
      <HowItWorks />
      <Pricing />
      <Portfolio />
      <Testimonials />
      <Contact />
      
      {/* Simple Footer */}
      <footer className="py-20 bg-background border-t border-border text-center">
        <div className="container mx-auto px-6">
          <div className="mb-8 flex justify-center text-foreground">
            <Logo width={160} height={40} />
          </div>
          <p className="text-muted text-xs font-black uppercase tracking-[0.2em]">
            © {new Date().getFullYear()} PIXELFORGE. All rights reserved.
          </p>
        </div>
      </footer>
    </main>
  );
}
