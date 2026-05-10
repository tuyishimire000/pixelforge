import { fetchCatalog, type ShowcaseCatalog, type ShowcaseSegment } from "@/lib/api";
import type {
  CatalogResponse,
  CategoryGroup,
  Segment,
  SubcategoryGroup,
  TaskGroup,
} from "@/types/catalog";

const UNCATEGORIZED = "Uncategorized";

export const PAGE_SIZE = 25;

export interface Paginated<T> {
  items: T[];
  page: number;
  totalPages: number;
  total: number;
}

export function paginate<T>(items: T[], page: number): Paginated<T> {
  const total = items.length;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const safePage = Math.max(1, Math.min(page, totalPages));
  const start = (safePage - 1) * PAGE_SIZE;
  return {
    items: items.slice(start, start + PAGE_SIZE),
    page: safePage,
    totalPages,
    total,
  };
}

function toSegment(s: ShowcaseSegment): Segment {
  const category = s.category ?? UNCATEGORIZED;
  const subcategory = s.subcategory ?? category;
  return {
    id: s.id,
    station: s.dataset_name,
    task: s.dataset_name,
    category,
    subcategory,
    frameCount: 0,
    durationSec: s.duration_s,
    segmentId: s.id,
    hasOverlay: s.has_overlay,
    hasRrd: s.has_rrd,
    startSec: 0,
    endSec: s.duration_s,
    cameraInfo: s.camera_info,
    handCoverage: s.hand_coverage,
    meanHandConfidence: s.mean_hand_confidence,
    thumbnailUrl: s.thumbnail_url,
  };
}

/**
 * Build catalog from the backend API response, grouping segments
 * by task and by category (same structure the pages expect).
 */
export async function buildCatalog(token: string): Promise<CatalogResponse> {
  const data: ShowcaseCatalog = await fetchCatalog(token);

  const allSegments = data.segments.map(toSegment);

  // Build task groups (backward compat)
  const segmentsByTask = new Map<string, Segment[]>();
  for (const seg of allSegments) {
    if (!segmentsByTask.has(seg.task)) {
      segmentsByTask.set(seg.task, []);
    }
    segmentsByTask.get(seg.task)!.push(seg);
  }

  const tasks: TaskGroup[] = Array.from(segmentsByTask.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([task, segments]) => {
      const sorted = segments.slice().sort((a, b) => {
        const aScore = (a.handCoverage ?? 0) * (a.meanHandConfidence ?? 0);
        const bScore = (b.handCoverage ?? 0) * (b.meanHandConfidence ?? 0);
        return bScore - aScore || a.id.localeCompare(b.id);
      });
      return {
        task,
        segmentCount: sorted.length,
        totalDurationSec: sorted.reduce((sum, s) => sum + s.durationSec, 0),
        segments: sorted,
      };
    });

  // Build category groups
  const byCat = new Map<string, Map<string, Segment[]>>();
  for (const seg of allSegments) {
    if (!byCat.has(seg.category)) {
      byCat.set(seg.category, new Map());
    }
    const subMap = byCat.get(seg.category)!;
    if (!subMap.has(seg.subcategory)) {
      subMap.set(seg.subcategory, []);
    }
    subMap.get(seg.subcategory)!.push(seg);
  }

  const categories: CategoryGroup[] = Array.from(byCat.entries())
    .map(([category, subMap]) => {
      const subcategories: SubcategoryGroup[] = Array.from(subMap.entries())
        .map(([subcategory, segments]) => {
          const sorted = segments.slice().sort((a, b) => {
            const aScore = (a.handCoverage ?? 0) * (a.meanHandConfidence ?? 0);
            const bScore = (b.handCoverage ?? 0) * (b.meanHandConfidence ?? 0);
            return bScore - aScore || a.id.localeCompare(b.id);
          });
          const avgQuality =
            sorted.reduce(
              (sum, s) => sum + (s.handCoverage ?? 0) * (s.meanHandConfidence ?? 0),
              0
            ) / (sorted.length || 1);
          return {
            subcategory,
            segmentCount: sorted.length,
            totalDurationSec: sorted.reduce((sum, s) => sum + s.durationSec, 0),
            segments: sorted,
            _avgQuality: avgQuality,
          };
        })
        .sort((a, b) => b._avgQuality - a._avgQuality || a.subcategory.localeCompare(b.subcategory))
        .map(({ _avgQuality, ...rest }) => rest);

      const allSegs = subcategories.flatMap((s) => s.segments);
      const catAvgQuality =
        allSegs.reduce(
          (sum, s) => sum + (s.handCoverage ?? 0) * (s.meanHandConfidence ?? 0),
          0
        ) / (allSegs.length || 1);

      return {
        category,
        subcategories,
        segmentCount: subcategories.reduce((n, s) => n + s.segmentCount, 0),
        totalDurationSec: subcategories.reduce((n, s) => n + s.totalDurationSec, 0),
        _avgQuality: catAvgQuality,
      };
    })
    .sort((a, b) => b._avgQuality - a._avgQuality || a.category.localeCompare(b.category))
    .map(({ _avgQuality, ...rest }) => rest);

  return { tasks, categories };
}
