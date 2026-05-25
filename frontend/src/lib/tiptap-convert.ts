import type { TocNode } from "@/types/consult";

// ==================== TipTap JSON Types ====================

interface TipTapMark {
  type: string;
  attrs?: Record<string, unknown>;
}

interface TipTapNode {
  type: string;
  attrs?: Record<string, unknown>;
  content?: TipTapNode[];
  text?: string;
  marks?: TipTapMark[];
}

// ==================== Helpers ====================

function getHeadingLevel(levelStr: string): number {
  const parts = levelStr.split(".").filter(Boolean);
  // "1." → heading level 2, "1.1." → level 3, "1.1.1." → level 4
  return Math.min(parts.length + 1, 6);
}

function processCatalogItem(item: TocNode): TipTapNode[] {
  const nodes: TipTapNode[] = [];
  const headingLevel = getHeadingLevel(item.level);

  // Heading node — title stored as editable text
  const assignee = typeof item.assignee === "string" ? item.assignee : "";
  nodes.push({
    type: "heading",
    attrs: {
      level: headingLevel,
      levelText: item.level,
      sectionId: String(item.id),
      ...(assignee ? { assignee } : {}),
    },
    content: [
      {
        type: "text",
        text: `${item.level} ${item.title}`,
      },
    ],
  });

  // Content paragraph
  if (item.content) {
    nodes.push({
      type: "paragraph",
      content: [
        {
          type: "text",
          text: item.content,
        },
      ],
    });
  } else {
    // Empty paragraph placeholder
    nodes.push({
      type: "paragraph",
      content: [],
    });
  }

  // Recursively process subheadings
  if (item.subheadings?.length > 0) {
    item.subheadings.forEach((sub) => {
      nodes.push(...processCatalogItem(sub));
    });
  }

  return nodes;
}

// ==================== Main Export ====================

export function catalogToTipTapJSON(
  articleTitle: string,
  catalog: TocNode[]
): { type: "doc"; content: TipTapNode[] } {
  const content: TipTapNode[] = [];

  // Article title as centered level-1 heading
  if (articleTitle) {
    content.push({
      type: "heading",
      attrs: {
        level: 1,
        textAlign: "center",
      },
      content: [
        {
          type: "text",
          text: articleTitle,
        },
      ],
    });
  }

  catalog.forEach((item) => {
    content.push(...processCatalogItem(item));
  });

  return {
    type: "doc",
    content,
  };
}

export function emptyTipTapJSON(): { type: "doc"; content: TipTapNode[] } {
  return {
    type: "doc",
    content: [
      {
        type: "paragraph",
        content: [],
      },
    ],
  };
}
