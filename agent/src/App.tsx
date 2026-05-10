import React, { useState, useEffect } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { 
  Monitor, 
  Settings, 
  User, 
  Play, 
  Square, 
  CloudUpload, 
  Database,
  CheckCircle,
  AlertCircle
} from "lucide-react";
import axios from "axios";

// Constants
const API_BASE = "http://localhost:3000"; // Should be configurable

const App = () => {
  const [view, setView] = useState<"login" | "dashboard">("login");
  const [user, setUser] = useState<any>(null);
  const [tasks, setTasks] = useState<any[]>([]);
  const [selectedTask, setSelectedTask] = useState<any>(null);
  const [isRecording, setIsRecording] = useState(false);
  const [status, setStatus] = useState("Idle");
  const [uploadProgress, setUploadProgress] = useState(0);

  // Auto-login or session check could go here

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    // Simplified login for demo
    // In real app, we'd use the /api/auth/login and store the token
    setView("dashboard");
    fetchTasks();
  };

  const fetchTasks = async () => {
    try {
      const res = await axios.get(`${API_BASE}/api/data/tasks`);
      setTasks(res.data);
    } catch (err) {
      console.error("Failed to fetch tasks");
    }
  };

  const toggleRecording = () => {
    if (isRecording) {
      stopRecording();
    } else {
      startRecording();
    }
  };

  const startRecording = () => {
    if (!selectedTask) return;
    setIsRecording(true);
    setStatus("Recording...");
    // Integration with Tauri recording commands would go here
  };

  const stopRecording = async () => {
    setIsRecording(false);
    setStatus("Finalizing...");
    
    // 1. Create episode entry
    try {
      const { data } = await axios.post(`${API_BASE}/api/data/episodes`, {
        collectionId: selectedTask.collections[0]?.id || "default",
        fileName: `rec_${Date.now()}.mp4`,
        contentType: "video/mp4"
      });

      setStatus("Uploading...");
      // 2. Perform direct S3 upload
      // await axios.put(data.uploadUrl, blob, { ...onUploadProgress ... })
      
      // 3. Mark as pending QC
      await axios.patch(`${API_BASE}/api/data/episodes/${data.episodeId}`, {
        status: "PENDING_QC"
      });

      setStatus("Done!");
      setTimeout(() => setStatus("Idle"), 3000);
    } catch (err) {
      console.error("Upload failed", err);
      setStatus("Failed");
    }
  };

  return (
    <div className="flex-1 flex flex-col p-6 overflow-hidden">
      <AnimatePresence mode="wait">
        {view === "login" ? (
          <motion.div 
            key="login"
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -20 }}
            className="flex-1 flex flex-col justify-center max-w-sm mx-auto w-full"
          >
            <div className="mb-8 text-center">
              <h1 className="text-3xl font-bold mb-2">PixelForge</h1>
              <p className="text-muted">Desktop Collection Agent</p>
            </div>
            <form onSubmit={handleLogin} className="space-y-4">
              <input 
                type="email" 
                placeholder="Email Address"
                className="w-full bg-card border border-border rounded-lg px-4 py-3 outline-none focus:border-primary transition-all"
              />
              <input 
                type="password" 
                placeholder="Password"
                className="w-full bg-card border border-border rounded-lg px-4 py-3 outline-none focus:border-primary transition-all"
              />
              <button className="w-full bg-primary text-white font-bold py-3 rounded-lg shadow-lg">
                Connect Agent
              </button>
            </form>
          </motion.div>
        ) : (
          <motion.div 
            key="dashboard"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="flex-1 flex flex-col"
          >
            <header className="flex justify-between items-center mb-8">
              <div className="flex items-center gap-3">
                <Monitor className="text-primary" size={24} />
                <div>
                  <h2 className="font-bold">Windows Station 01</h2>
                  <p className="text-[10px] text-muted uppercase tracking-widest font-black">Online & Ready</p>
                </div>
              </div>
              <button className="p-2 hover:bg-card rounded-lg transition-all text-muted">
                <Settings size={20} />
              </button>
            </header>

            <main className="flex-1 space-y-6">
              <div className="p-6 glass rounded-2xl">
                <label className="block text-[10px] font-black uppercase tracking-widest text-muted mb-4">Select Active Task</label>
                <div className="grid gap-3">
                  {tasks.map(task => (
                    <button 
                      key={task.id}
                      onClick={() => setSelectedTask(task)}
                      className={`p-4 rounded-xl border flex justify-between items-center transition-all ${
                        selectedTask?.id === task.id ? 'bg-primary/10 border-primary' : 'bg-background/50 border-border hover:border-muted'
                      }`}
                    >
                      <div className="text-left">
                        <p className="font-bold text-sm">{task.title}</p>
                        <p className="text-xs text-muted">Batch: {task.collections[0]?.name || 'N/A'}</p>
                      </div>
                      {selectedTask?.id === task.id && <CheckCircle size={16} className="text-primary" />}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex-1 flex flex-col justify-center items-center gap-8 py-8">
                <div className={`relative p-1 rounded-full ${isRecording ? 'bg-red-500/20' : 'bg-primary/20'}`}>
                  <button 
                    onClick={toggleRecording}
                    disabled={!selectedTask}
                    className={`w-24 h-24 rounded-full flex items-center justify-center transition-all shadow-2xl disabled:opacity-50 ${
                      isRecording ? 'bg-red-500 hover:bg-red-600' : 'bg-primary hover:bg-primary/90'
                    }`}
                  >
                    {isRecording ? <Square size={32} fill="white" /> : <Play size={32} fill="white" className="ml-1" />}
                  </button>
                  {isRecording && (
                    <motion.div 
                      animate={{ scale: [1, 1.2, 1] }}
                      transition={{ repeat: Infinity, duration: 1.5 }}
                      className="absolute -top-1 -right-1 w-4 h-4 bg-red-500 rounded-full border-2 border-background"
                    />
                  )}
                </div>

                <div className="text-center">
                  <p className="text-xl font-bold tracking-tight mb-1">{status}</p>
                  <p className="text-xs text-muted font-medium">
                    {isRecording ? "00:12:45 • Recording Screen" : "Ready to start collection"}
                  </p>
                </div>
              </div>
            </main>

            <footer className="mt-auto pt-6 border-t border-border flex justify-between items-center">
              <div className="flex items-center gap-2">
                <CloudUpload size={14} className={status === "Uploading..." ? "animate-bounce text-primary" : "text-muted"} />
                <span className="text-[10px] font-black uppercase text-muted tracking-widest">
                  {status === "Uploading..." ? `Uploading ${uploadProgress}%` : "No pending uploads"}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <div className="w-2 h-2 rounded-full bg-green-500" />
                <span className="text-[10px] font-black uppercase text-muted tracking-widest">Server Sync: OK</span>
              </div>
            </footer>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
};

export default App;
