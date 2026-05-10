# Annotation Viewer

Standalone local app for reviewing and editing annotation pipeline output. Reuses the webapp's NLE-style timeline editor components — runs fully offline with no cloud API or auth.

## Quick Start

```bash
cd annotation/viewer
bun install
bun run dev -- --dir ../benchmark/output
# Open http://localhost:4100
```

## Demo

Use the benchmark output directory which contains 4 cross-embodiment episodes with multi-camera video:

```bash
bun run dev -- --dir ../benchmark/output
```

This loads episodes from ALOHA, DROID, Franka, and Jaco robots with full pipeline artifacts (vocabulary, segments, agreement scores, narrations).

## Usage

```bash
# Point at any pipeline output directory
bun run dev -- --dir /path/to/pipeline/output

# Production mode
bun start -- --dir /path/to/pipeline/output
```

The `--dir` argument should point to a directory containing episode subdirectories, each with `run_*` folders produced by the annotation pipeline.

### Expected directory structure

```
output/
  episode_000000/
    run_20260307_074522/
      00_context.json
      00a_generated_vocabulary.json   (optional)
      08_segments_final.json
      09_summary.json
      10_segments_edited.json         (created on save)
  episode_000001/
    run_.../
      ...
```

Or nested under dataset names:

```
output/
  aloha-tape-ep-005/
    run_20260307_074522/
      ...
  droid-ep-006/
    run_20260307_074401/
      ...
```

When multiple `run_*` directories exist for an episode, the latest (lexicographically) is used.

## Features

- Multi-camera synchronized video playback with grid view
- Zoomable timeline with colored segments proportional to frame ranges
- Drag segment boundaries with pointer capture for frame-level precision
- Split (S), merge (M), delete (Del) segments with keyboard shortcuts
- Undo/redo (Ctrl+Z / Ctrl+Shift+Z) with 100-step history
- Label editing via vocabulary-constrained dropdown with search
- Bimanual arm label editing (left/right) with canonical label derivation
- Narration editing per segment
- Auto-save to `10_segments_edited.json` (1s debounce)
- Episode navigation with prev/next ([ / ] keys)
- Pipeline summary display (costs, agreement, adapters)
- Confidence breakdown visualization (boundary, agreement, stability)
- Low-consensus segment warnings with hatch overlay
- Download edited JSON as backup
- Always dark mode

## Keyboard Shortcuts

### Playback
| Key | Action |
|-----|--------|
| Space | Play / Pause |
| Left / Right | Frame step |
| Shift + Left / Right | 1 second jump |
| [ / ] | Speed down / up |

### Editing
| Key | Action |
|-----|--------|
| S | Split at playhead |
| M | Merge with next segment |
| Delete | Delete selected segment |
| Ctrl+Z | Undo |
| Ctrl+Shift+Z | Redo |

### Navigation
| Key | Action |
|-----|--------|
| [ / ] | Previous / next episode (when not editing text) |

## Architecture

- **Server** (`src/index.ts`): Bun.serve with episode discovery, video proxy, JSON read/write
- **Frontend** (`src/app.tsx`): React 19 SPA with Zustand state management
- **Timeline store** (`stores/timeline-store.ts`): Copied from webapp, manages segments with Zundo undo/redo
- **Video player** (`components/video/sync-video-player.tsx`): Multi-camera sync with transport controls
- **Timeline** (`components/timeline/`): Segment bar, blocks, playhead, toolbar, label dropdown

### API Routes

| Route | Method | Description |
|-------|--------|-------------|
| `/api/episodes` | GET | List all discovered episodes |
| `/api/episodes/:id` | GET | Load episode data (context, vocabulary, segments, summary) |
| `/api/episodes/:id/save` | POST | Write `10_segments_edited.json` |
| `/videos?path=...` | GET | Stream video file (allowlisted paths only) |

### Video Proxy Security

The server builds an allowlist of video file paths at startup from all discovered `00_context.json` `video_paths` entries. The `/videos` endpoint only serves paths present in this allowlist.

## Tech Stack

| Component | Technology |
|-----------|------------|
| Runtime | Bun |
| Server | Bun.serve with HTML imports |
| Frontend | React 19, Zustand, Zundo, Immer |
| Styling | Tailwind CSS 4, shadcn/ui (Radix primitives) |
| Icons | Lucide React |
| Fonts | DM Sans, DM Serif Display, JetBrains Mono |
