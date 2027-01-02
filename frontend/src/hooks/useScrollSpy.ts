import { useEffect, useState } from "react";

export interface UseScrollSpyOptions {
  /** IntersectionObserver rootMargin，默认 `-42% 0px -52% 0px`（视线中段命中即激活） */
  rootMargin?: string;
  threshold?: number;
  /** 章节节点异步渲染时，改变此值可重新绑定观察（例如传入 markdown 长度） */
  refreshKey?: string | number;
}

const DEFAULT_ROOT_MARGIN = "-42% 0px -52% 0px";

/**
 * 长文档章节 scroll-spy：返回当前应高亮的章节 id（`ids` 中靠前者优先）。
 * 未找到任何章节节点时回落为 `ids[0]`；`ids` 为空返回空串。
 */
export function useScrollSpy(ids: string[], options: UseScrollSpyOptions = {}): string {
  const { rootMargin = DEFAULT_ROOT_MARGIN, threshold = 0, refreshKey } = options;
  const idsKey = ids.join("|");
  const [activeId, setActiveId] = useState<string>(ids[0] || "");

  useEffect(() => {
    const list = idsKey ? idsKey.split("|") : [];
    if (!list.length) {
      setActiveId("");
      return undefined;
    }
    const visible = new Set<string>();
    const pick = () => {
      const next = list.find((id) => visible.has(id));
      setActiveId(next || list[0]);
    };

    const targets = list
      .map((id) => ({ id, node: document.getElementById(id) }))
      .filter((entry): entry is { id: string; node: HTMLElement } => Boolean(entry.node));

    if (!targets.length || typeof IntersectionObserver === "undefined") {
      setActiveId(list[0]);
      return undefined;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const id = (entry.target as HTMLElement).id;
          if (!id) continue;
          if (entry.isIntersecting) visible.add(id);
          else visible.delete(id);
        }
        pick();
      },
      { rootMargin, threshold },
    );
    targets.forEach(({ node }) => observer.observe(node));
    return () => observer.disconnect();
  }, [idsKey, rootMargin, threshold, refreshKey]);

  return activeId;
}

export default useScrollSpy;
