import type { TocNode } from "@/types/consult";

// ==================== TipTap JSON Types ====================

/**
 * Paragraph separator — used to preserve paragraph boundaries through
 * the save/load cycle. Content is saved with paragraphs joined by this
 * separator, then split back into separate <paragraph> nodes on load.
 */
export const PARA_SEP = "\n¶¶¶PARA¶¶¶\n";

interface TipTapMark {
  type: string;
  attrs?: Record<string, unknown>;
}

export interface TipTapNode {
  type: string;
  attrs?: Record<string, unknown>;
  content?: TipTapNode[];
  text?: string;
  marks?: TipTapMark[];
}

// ==================== Helpers ====================

/**
 * Parse [KB{n}] / [WEB{n}] markers into TipTap text nodes with citation marks,
 * so they survive page refresh.
 */
function parseCitationText(text: string): TipTapNode[] {
  const nodes: TipTapNode[] = [];
  const regex = /\[(KB\d+|WEB\d+)\]/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push({ type: "text", text: text.slice(lastIndex, match.index) });
    }
    nodes.push({
      type: "text",
      text: match[0],
      marks: [{ type: "citation", attrs: { id: match[1] } }],
    });
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    nodes.push({ type: "text", text: text.slice(lastIndex) });
  }
  return nodes;
}

function getHeadingLevel(levelStr: string): number {
  const parts = levelStr.split(".").filter(Boolean);
  // "1." → heading level 2, "1.1." → level 3, "1.1.1." → level 4
  return Math.min(parts.length + 1, 6);
}

function processCatalogItem(
  item: TocNode,
  richBlocks?: TipTapNode[]
): TipTapNode[] {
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

  // Pre-serialized rich blocks (tables, etc.) — insert before text paragraphs
  if (richBlocks && richBlocks.length > 0) {
    nodes.push(...richBlocks);
  }

  // Text content paragraphs (may coexist with rich blocks)
  if (item.content) {
    const paragraphs = item.content.split(PARA_SEP);
    paragraphs.forEach((paraText) => {
      nodes.push({
        type: "paragraph",
        content: parseCitationText(paraText),
      });
    });
  } else if (!richBlocks?.length) {
    // Empty paragraph placeholder only when there's no content at all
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
  catalog: TocNode[],
  richBlockMap?: Map<string, TipTapNode[]>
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
    const blocks = richBlockMap?.get(String(item.id));
    content.push(...processCatalogItem(item, blocks));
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
