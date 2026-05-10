import { create } from "zustand";
import type {
  EpisodeListItem,
  PipelineContext,
  PipelineSummary,
  VocabularyLabel,
} from "@/lib/types";

interface ViewerState {
  outputDir: string;
  episodes: EpisodeListItem[];
  currentEpisodeId: string | null;
  isLoading: boolean;

  // Episode data cache
  currentContext: PipelineContext | null;
  currentVocabulary: VocabularyLabel[];
  currentSegments: unknown[];
  currentSummary: PipelineSummary | null;

  // Actions
  setEpisodes: (episodes: EpisodeListItem[]) => void;
  setOutputDir: (dir: string) => void;
  selectEpisode: (id: string | null) => void;
  setLoading: (loading: boolean) => void;
  setEpisodeData: (data: {
    context: PipelineContext | null;
    vocabulary: VocabularyLabel[];
    segments: unknown[];
    summary: PipelineSummary | null;
  }) => void;
}

export const useViewerStore = create<ViewerState>()((set) => ({
  outputDir: "",
  episodes: [],
  currentEpisodeId: null,
  isLoading: false,

  currentContext: null,
  currentVocabulary: [],
  currentSegments: [],
  currentSummary: null,

  setEpisodes: (episodes) => set({ episodes }),
  setOutputDir: (dir) => set({ outputDir: dir }),
  selectEpisode: (id) => set({ currentEpisodeId: id }),
  setLoading: (loading) => set({ isLoading: loading }),
  setEpisodeData: (data) =>
    set({
      currentContext: data.context,
      currentVocabulary: data.vocabulary,
      currentSegments: data.segments,
      currentSummary: data.summary,
    }),
}));
