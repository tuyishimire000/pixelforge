// Bun.serve server for the annotation viewer.
//
// Discovers episodes from a --dir CLI argument, serves video files via proxy,
// and provides read/write endpoints for pipeline JSON artifacts.

import { serve } from "bun";
import { readdir, stat } from "node:fs/promises";
import { join, resolve, basename, dirname } from "node:path";
import index from "./index.html";

// ── CLI argument parsing ────────────────────────────────────────────────────

function parseDir(): string {
  const args = process.argv.slice(2);
  const dirIdx = args.indexOf("--dir");
  if (dirIdx === -1 || dirIdx + 1 >= args.length) {
    console.error("Usage: bun run dev -- --dir /path/to/pipeline/output");
    console.error("       bun src/index.ts --dir /path/to/pipeline/output");
    process.exit(1);
  }
  return resolve(args[dirIdx + 1]!);
}

const OUTPUT_DIR = parseDir();

// ── Types ───────────────────────────────────────────────────────────────────

interface EpisodeEntry {
  id: string;
  runDir: string;
  episodeIndex: number;
  taskName: string;
  datasetName: string;
  hasEdits: boolean;
  segmentCount: number;
}

// ── Episode discovery ───────────────────────────────────────────────────────

// Allowlist of video paths for security validation
const allowedVideoPaths = new Set<string>();

async function fileExists(path: string): Promise<boolean> {
  try {
    await stat(path);
    return true;
  } catch {
    return false;
  }
}

async function readJsonSafe(path: string): Promise<unknown | null> {
  try {
    const file = Bun.file(path);
    if (!(await file.exists())) return null;
    return await file.json();
  } catch {
    return null;
  }
}

async function discoverEpisodes(): Promise<EpisodeEntry[]> {
  const episodes: EpisodeEntry[] = [];

  // Scan {OUTPUT_DIR}/{dataset-or-episode-id}/run_* or
  // {OUTPUT_DIR}/{dataset}/{episode_id}/run_*
  // We handle both flat and nested layouts.
  const topEntries = await readdir(OUTPUT_DIR, { withFileTypes: true }).catch(
    () => [],
  );

  for (const topEntry of topEntries) {
    if (!topEntry.isDirectory()) continue;
    const topDir = join(OUTPUT_DIR, topEntry.name);

    // Check if this directory itself has run_* subdirs (flat layout)
    const subEntries = await readdir(topDir, { withFileTypes: true }).catch(
      () => [],
    );

    // Look for run_* dirs at this level
    const runDirs = subEntries.filter(
      (e) => e.isDirectory() && e.name.startsWith("run_"),
    );

    if (runDirs.length > 0) {
      // This is an episode directory — pick latest run
      const latestRun = runDirs.sort((a, b) => b.name.localeCompare(a.name))[0]!;
      const runPath = join(topDir, latestRun.name);
      const entry = await buildEpisodeEntry(topEntry.name, runPath, topEntry.name);
      if (entry) episodes.push(entry);
    } else {
      // Nested: check each subdir for run_* (dataset/episode_id/run_*)
      for (const subEntry of subEntries) {
        if (!subEntry.isDirectory()) continue;
        const subDir = join(topDir, subEntry.name);

        const subSubEntries = await readdir(subDir, {
          withFileTypes: true,
        }).catch(() => []);
        const subRunDirs = subSubEntries.filter(
          (e) => e.isDirectory() && e.name.startsWith("run_"),
        );

        if (subRunDirs.length > 0) {
          const latestRun = subRunDirs.sort((a, b) =>
            b.name.localeCompare(a.name),
          )[0]!;
          const runPath = join(subDir, latestRun.name);
          const episodeId = `${topEntry.name}/${subEntry.name}`;
          const entry = await buildEpisodeEntry(episodeId, runPath, topEntry.name);
          if (entry) episodes.push(entry);
        }
      }
    }
  }

  // Sort by episode index
  episodes.sort((a, b) => a.episodeIndex - b.episodeIndex);

  console.log(`Discovered ${episodes.length} episodes in ${OUTPUT_DIR}`);
  return episodes;
}

async function buildEpisodeEntry(
  id: string,
  runDir: string,
  datasetName: string,
): Promise<EpisodeEntry | null> {
  // Must have 08_segments_final.json
  const segmentsPath = join(runDir, "08_segments_final.json");
  if (!(await fileExists(segmentsPath))) return null;

  const context = (await readJsonSafe(
    join(runDir, "00_context.json"),
  )) as Record<string, unknown> | null;

  const hasEdits = await fileExists(join(runDir, "10_segments_edited.json"));

  // Count segments from the edited file if it exists, otherwise from final
  const segFile = hasEdits
    ? join(runDir, "10_segments_edited.json")
    : segmentsPath;
  const segments = (await readJsonSafe(segFile)) as unknown[] | null;
  const segmentCount = Array.isArray(segments) ? segments.length : 0;

  // Register video paths in allowlist
  if (context?.video_paths && typeof context.video_paths === "object") {
    for (const vpath of Object.values(
      context.video_paths as Record<string, string>,
    )) {
      if (typeof vpath === "string") {
        allowedVideoPaths.add(resolve(vpath));
      }
    }
  }

  const taskContext =
    context?.task_context && typeof context.task_context === "object"
      ? (context.task_context as Record<string, unknown>)
      : null;

  return {
    id,
    runDir,
    episodeIndex:
      typeof context?.episode_index === "number" ? context.episode_index : 0,
    taskName: (taskContext?.name as string) ?? "",
    datasetName,
    hasEdits,
    segmentCount,
  };
}

// ── Episode index ───────────────────────────────────────────────────────────

let episodeIndex: EpisodeEntry[] = [];
const episodeMap = new Map<string, EpisodeEntry>();

async function initEpisodeIndex() {
  episodeIndex = await discoverEpisodes();
  episodeMap.clear();
  for (const ep of episodeIndex) {
    episodeMap.set(ep.id, ep);
  }
}

// ── Route handlers ──────────────────────────────────────────────────────────

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

async function handleGetEpisodes(): Promise<Response> {
  return jsonResponse({
    outputDir: OUTPUT_DIR,
    episodes: episodeIndex.map((ep) => ({
      id: ep.id,
      runDir: ep.runDir,
      taskName: ep.taskName,
      datasetName: ep.datasetName,
      hasEdits: ep.hasEdits,
      segmentCount: ep.segmentCount,
      episodeIndex: ep.episodeIndex,
    })),
  });
}

async function handleGetEpisode(id: string): Promise<Response> {
  const ep = episodeMap.get(id);
  if (!ep) {
    return jsonResponse({ error: "Episode not found" }, 404);
  }

  const [context, vocabulary, editedSegments, finalSegments, summary] =
    await Promise.all([
      readJsonSafe(join(ep.runDir, "00_context.json")),
      readJsonSafe(join(ep.runDir, "00a_generated_vocabulary.json")),
      readJsonSafe(join(ep.runDir, "10_segments_edited.json")),
      readJsonSafe(join(ep.runDir, "08_segments_final.json")),
      readJsonSafe(join(ep.runDir, "09_summary.json")),
    ]);

  // Prefer edited segments over final
  const segments = editedSegments ?? finalSegments;

  // Extract vocabulary labels from generated vocabulary
  let vocabLabels: unknown[] = [];
  if (vocabulary && typeof vocabulary === "object") {
    const vocab = vocabulary as Record<string, unknown>;
    if (Array.isArray(vocab.labels)) {
      vocabLabels = vocab.labels;
    }
  }

  return jsonResponse({
    context,
    vocabulary: vocabLabels,
    segments: Array.isArray(segments) ? segments : [],
    summary,
  });
}

async function handleSaveEpisode(
  id: string,
  req: Request,
): Promise<Response> {
  const ep = episodeMap.get(id);
  if (!ep) {
    return jsonResponse({ error: "Episode not found" }, 404);
  }

  const segments = await req.json();
  if (!Array.isArray(segments)) {
    return jsonResponse({ error: "Expected array of segments" }, 400);
  }

  const outPath = join(ep.runDir, "10_segments_edited.json");
  await Bun.write(outPath, JSON.stringify(segments, null, 2));

  // Update index
  ep.hasEdits = true;
  ep.segmentCount = segments.length;

  return jsonResponse({ ok: true, path: outPath });
}

async function handleVideoProxy(req: Request): Promise<Response> {
  const url = new URL(req.url);
  const videoPath = url.searchParams.get("path");

  if (!videoPath) {
    return new Response("Missing path parameter", { status: 400 });
  }

  const resolved = resolve(videoPath);

  // Security: only serve paths from the allowlist
  if (!allowedVideoPaths.has(resolved)) {
    return new Response("Forbidden: path not in allowlist", { status: 403 });
  }

  const file = Bun.file(resolved);
  if (!(await file.exists())) {
    return new Response("Video not found", { status: 404 });
  }

  // Bun.file() handles Range headers automatically
  return new Response(file);
}

// ── Server ──────────────────────────────────────────────────────────────────

await initEpisodeIndex();

const server = serve({
  hostname: "0.0.0.0",
  port: 4100,

  routes: {
    "/api/episodes": {
      GET: () => handleGetEpisodes(),
    },

    "/api/episodes/:id": {
      GET: (req) => handleGetEpisode(decodeURIComponent(req.params.id)),
    },

    "/api/episodes/:id/save": {
      POST: (req) =>
        handleSaveEpisode(decodeURIComponent(req.params.id), req),
    },

    "/videos": {
      GET: (req) => handleVideoProxy(req),
    },

    // Catch-all for SPA
    "/*": index,
  },

  development: process.env.NODE_ENV !== "production" && {
    hmr: true,
    console: true,
  },
});

console.log(`Annotation Viewer running at ${server.url}`);
console.log(`Output dir: ${OUTPUT_DIR}`);
console.log(`Episodes: ${episodeIndex.length}`);
