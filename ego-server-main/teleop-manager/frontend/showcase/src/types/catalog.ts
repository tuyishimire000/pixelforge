export interface CameraInfo {
  fx: number;
  fy: number;
  ppx: number;
  ppy: number;
}

export interface Segment {
  /** Backend segment UUID */
  id: string;
  /** Dataset name (used as station/task for display) */
  station: string;
  /** Task name */
  task: string;
  /** Umbrella category, e.g. "Kitchen" */
  category: string;
  /** Granular subcategory, e.g. "Washing Dishes" */
  subcategory: string;
  /** Placeholder — HDF5 parsing deferred */
  frameCount: number;
  /** Duration in seconds */
  durationSec: number;
  /** Backend segment ID for presigning */
  segmentId: string;
  /** Whether overlay video is available */
  hasOverlay: boolean;
  /** Whether RRD 3D visualization is available */
  hasRrd: boolean;
  /** Segment start time within episode video (seconds) */
  startSec: number;
  /** Segment end time within episode video (seconds) */
  endSec: number;
  /** Camera intrinsics (fx, fy, ppx, ppy) — null if not yet populated */
  cameraInfo: CameraInfo | null;
  /** Fraction of frames with at least one hand detected (0-1) */
  handCoverage: number | null;
  /** Mean detection confidence across all detected hands (0-1) */
  meanHandConfidence: number | null;
  /** Presigned overlay thumbnail URL (from catalog response) */
  thumbnailUrl: string | null;
}

export interface TaskGroup {
  task: string;
  segmentCount: number;
  totalDurationSec: number;
  segments: Segment[];
}

export interface SubcategoryGroup {
  subcategory: string;
  segmentCount: number;
  totalDurationSec: number;
  segments: Segment[];
}

export interface CategoryGroup {
  category: string;
  subcategories: SubcategoryGroup[];
  segmentCount: number;
  totalDurationSec: number;
}

export interface CatalogResponse {
  tasks: TaskGroup[];
  categories: CategoryGroup[];
}
