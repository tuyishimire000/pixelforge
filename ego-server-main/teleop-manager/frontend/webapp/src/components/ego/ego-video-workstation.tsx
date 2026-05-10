// Shared video player + segment editor workstation used by the episode review page.

import type { RefObject } from "react";
import { Loader2, XCircle, RefreshCw, Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SegmentEditor } from "@/components/ego/segment-editor/segment-editor";
import type { FilmstripHandle } from "@/components/ego/segment-editor/filmstrip";
import type { EgoEpisode } from "@/lib/types";

interface EgoVideoWorkstationProps {
  episodeId: string;
  episode: EgoEpisode;
  presignedUrl: string | null;
  rawDownloadUrl?: string | null;
  overlayUrl?: string | null;
  onClearOverlay?: () => void;
  videoError: string | null;
  videoLoading: boolean;
  videoRetryKey: number;
  onVideoError: () => void;
  onVideoCanPlay: () => void;
  onRetry: () => void;
  videoRef: RefObject<HTMLVideoElement | null>;
  filmstripRef: RefObject<FilmstripHandle | null>;
  datasetApproved: boolean;
  onExtract: () => void;
  extractPending: boolean;
}

export function EgoVideoWorkstation({
  episodeId,
  episode,
  presignedUrl,
  rawDownloadUrl,
  overlayUrl,
  onClearOverlay,
  videoError,
  videoLoading,
  videoRetryKey,
  onVideoError,
  onVideoCanPlay,
  onRetry,
  videoRef,
  filmstripRef,
  datasetApproved,
  onExtract,
  extractPending,
}: EgoVideoWorkstationProps) {
  const activeUrl = overlayUrl || presignedUrl;
  const hasVideo = activeUrl && !videoError;

  return (
    <div className="flex flex-col gap-3">
      <div className="rounded-lg border border-border bg-black aspect-video flex items-center justify-center overflow-hidden relative">
        {overlayUrl && onClearOverlay && (
          <div className="absolute top-2 left-2 z-20">
            <button
              onClick={onClearOverlay}
              className="flex items-center gap-1.5 bg-purple-600/90 hover:bg-purple-600 text-white text-xs font-medium px-2.5 py-1 rounded-full backdrop-blur-sm transition-colors"
            >
              <span>Viewing overlay</span>
              <XCircle className="size-3" />
            </button>
          </div>
        )}
        {hasVideo ? (
          <>
            {videoLoading && (
              <div className="absolute inset-0 flex items-center justify-center z-10">
                <Loader2 className="size-8 text-muted-foreground animate-spin" />
              </div>
            )}
            <video
              key={`${videoRetryKey}-${overlayUrl ? "overlay" : "proxy"}`}
              ref={videoRef}
              src={activeUrl}
              crossOrigin="anonymous"
              preload="metadata"
              className="w-full h-full object-contain"
              autoPlay
              muted
              playsInline
              onCanPlay={onVideoCanPlay}
              onError={onVideoError}
            />
          </>
        ) : (
          <div className="flex flex-col items-center gap-2 text-sm text-muted-foreground">
            {videoError ? (
              <>
                <XCircle className="size-6 text-destructive" />
                <span className="text-center max-w-xs">{videoError}</span>
                <Button variant="outline" size="sm" onClick={onRetry}>
                  <RefreshCw className="size-3.5" />
                  Retry
                </Button>
                {rawDownloadUrl && (
                  <Button variant="outline" size="sm" asChild>
                    <a href={rawDownloadUrl} target="_blank" rel="noreferrer">
                      <Download className="size-3.5" />
                      Download raw
                    </a>
                  </Button>
                )}
              </>
            ) : episode.proxy_status === "generating" ? (
              <>
                <Loader2 className="size-6 animate-spin" />
                <span>Generating proxy video...</span>
              </>
            ) : episode.proxy_status === "failed" ? (
              <>
                <XCircle className="size-6 text-destructive" />
                <span>Proxy generation failed</span>
                {rawDownloadUrl && (
                  <Button variant="outline" size="sm" asChild>
                    <a href={rawDownloadUrl} target="_blank" rel="noreferrer">
                      <Download className="size-3.5" />
                      Download raw
                    </a>
                  </Button>
                )}
              </>
            ) : episode.proxy_status === "ready" ? (
              <span>Loading video...</span>
            ) : (
              <>
                <Loader2 className="size-6 animate-spin" />
                <span>Proxy video pending...</span>
              </>
            )}
          </div>
        )}
      </div>

      {hasVideo && (
        <SegmentEditor
          videoRef={videoRef}
          filmstripRef={filmstripRef}
          videoUrl={presignedUrl}
          episodeId={episodeId}
          duration={episode.duration_s}
          datasetApproved={datasetApproved}
          onExtract={onExtract}
          extractPending={extractPending}
        />
      )}
    </div>
  );
}
