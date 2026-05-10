"use client";

import React, { useState, useEffect } from "react";
import axios from "axios";
import { Database, Plus, Play, Pause, CheckCircle, Clock, Video, Trash2, ExternalLink } from "lucide-react";

const DataCollectionPanel = () => {
  const [tasks, setTasks] = useState<any[]>([]);
  const [episodes, setEpisodes] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreateTask, setShowCreateTask] = useState(false);
  const [newTask, setNewTask] = useState({ title: "", description: "" });

  useEffect(() => {
    fetchTasks();
    fetchEpisodes();
  }, []);

  const fetchTasks = async () => {
    try {
      const res = await axios.get("/api/data/tasks");
      setTasks(res.data);
    } catch (err) {
      console.error("Failed to fetch tasks");
    }
  };

  const fetchEpisodes = async () => {
    try {
      const res = await axios.get("/api/data/episodes");
      setEpisodes(res.data);
    } catch (err) {
      console.error("Failed to fetch episodes");
    } finally {
      setLoading(false);
    }
  };

  const handleCreateTask = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await axios.post("/api/data/tasks", newTask);
      setNewTask({ title: "", description: "" });
      setShowCreateTask(false);
      fetchTasks();
    } catch (err) {
      console.error("Failed to create task");
    }
  };

  const updateEpisodeStatus = async (id: string, status: string) => {
    try {
      await axios.patch(`/api/data/episodes/${id}`, { status });
      fetchEpisodes();
    } catch (err) {
      console.error("Failed to update episode");
    }
  };

  const deleteEpisode = async (id: string) => {
    if (!confirm("Are you sure you want to delete this episode?")) return;
    try {
      await axios.delete(`/api/data/episodes/${id}`);
      fetchEpisodes();
    } catch (err) {
      console.error("Failed to delete episode");
    }
  };

  return (
    <div className="space-y-12">
      {/* Tasks Section */}
      <section>
        <div className="flex justify-between items-center mb-6">
          <h2 className="text-xl font-bold flex items-center gap-2">
            <Database className="text-primary" size={24} /> Data Collection Tasks
          </h2>
          <button 
            onClick={() => setShowCreateTask(true)}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-white text-sm font-bold rounded-lg hover:bg-primary/90 transition-all shadow-lg"
          >
            <Plus size={18} /> New Task
          </button>
        </div>

        {showCreateTask && (
          <div className="mb-8 p-6 bg-card border border-border rounded-lg shadow-2xl">
            <form onSubmit={handleCreateTask} className="space-y-4">
              <div>
                <label className="block text-xs font-black uppercase tracking-widest text-muted mb-2">Task Title</label>
                <input 
                  type="text" 
                  required
                  value={newTask.title}
                  onChange={(e) => setNewTask({ ...newTask, title: e.target.value })}
                  className="w-full bg-background border border-border rounded-lg px-4 py-3 text-sm focus:border-primary outline-none transition-all"
                  placeholder="e.g. Website Navigation Recording"
                />
              </div>
              <div>
                <label className="block text-xs font-black uppercase tracking-widest text-muted mb-2">Description</label>
                <textarea 
                  value={newTask.description}
                  onChange={(e) => setNewTask({ ...newTask, description: e.target.value })}
                  className="w-full bg-background border border-border rounded-lg px-4 py-3 text-sm focus:border-primary outline-none transition-all min-h-[100px]"
                  placeholder="Describe the collection goals..."
                />
              </div>
              <div className="flex gap-4">
                <button type="submit" className="px-6 py-2 bg-primary text-white font-bold rounded-lg text-sm">Create Task</button>
                <button type="button" onClick={() => setShowCreateTask(false)} className="px-6 py-2 bg-muted/20 text-muted font-bold rounded-lg text-sm">Cancel</button>
              </div>
            </form>
          </div>
        )}

        <div className="grid gap-4">
          {tasks.map((task) => (
            <div key={task.id} className="p-6 bg-card border border-border rounded-lg flex justify-between items-center shadow-xl">
              <div>
                <h3 className="font-bold text-lg mb-1">{task.title}</h3>
                <p className="text-muted text-sm">{task.description}</p>
                <div className="mt-2 flex gap-4">
                  <span className="text-[10px] font-black uppercase tracking-tighter px-2 py-0.5 rounded bg-primary/10 text-primary">{task.status}</span>
                  <span className="text-[10px] font-black uppercase tracking-tighter text-muted">{task.collections?.length || 0} Collections</span>
                </div>
              </div>
              <div className="flex gap-2">
                {/* Future actions: Pause, Complete, Delete Task */}
              </div>
            </div>
          ))}
          {tasks.length === 0 && <p className="text-center py-10 text-muted">No active tasks found.</p>}
        </div>
      </section>

      {/* Episodes Section */}
      <section>
        <h2 className="text-xl font-bold flex items-center gap-2 mb-6">
          <Video className="text-primary" size={24} /> Recent Episodes
        </h2>
        <div className="grid gap-4">
          {episodes.map((ep) => (
            <div key={ep.id} className="p-6 bg-card border border-border rounded-lg flex flex-col md:flex-row justify-between items-start md:items-center gap-6 shadow-xl">
              <div className="flex items-center gap-4">
                <div className="w-12 h-12 bg-primary/10 rounded-lg flex items-center justify-center text-primary">
                  <Video size={20} />
                </div>
                <div>
                  <h4 className="font-bold text-sm">Episode {ep.id.slice(-6)}</h4>
                  <p className="text-xs text-muted">{ep.operator.name} • {new Date(ep.createdAt).toLocaleString()}</p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-4">
                <div className="px-3 py-1 bg-background border border-border rounded-full flex items-center gap-2">
                  <div className={`w-2 h-2 rounded-full ${
                    ep.status === 'APPROVED' ? 'bg-green-500' :
                    ep.status === 'REJECTED' ? 'bg-red-500' :
                    ep.status === 'PENDING_QC' ? 'bg-yellow-500' : 'bg-blue-500'
                  }`} />
                  <span className="text-[10px] font-black uppercase tracking-widest">{ep.status.replace('_', ' ')}</span>
                </div>

                <div className="flex items-center gap-2">
                  <select 
                    value={ep.status}
                    onChange={(e) => updateEpisodeStatus(ep.id, e.target.value)}
                    className="bg-background border border-border text-[10px] font-black uppercase rounded-lg px-3 py-1.5 outline-none focus:border-primary transition-all"
                  >
                    <option value="PENDING_QC">Pending QC</option>
                    <option value="APPROVED">Approve</option>
                    <option value="REJECTED">Reject</option>
                  </select>
                  
                  {ep.videoUrl && (
                    <a 
                      href={ep.videoUrl} 
                      target="_blank" 
                      rel="noopener noreferrer"
                      className="p-2 bg-primary/10 text-primary rounded-lg hover:bg-primary/20 transition-all"
                      title="View Video"
                    >
                      <ExternalLink size={16} />
                    </a>
                  )}

                  <button 
                    onClick={() => deleteEpisode(ep.id)}
                    className="p-2 bg-red-500/10 text-red-500 rounded-lg hover:bg-red-500/20 transition-all"
                    title="Delete"
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              </div>
            </div>
          ))}
          {episodes.length === 0 && <p className="text-center py-10 text-muted">No episodes recorded yet.</p>}
        </div>
      </section>
    </div>
  );
};

export default DataCollectionPanel;
