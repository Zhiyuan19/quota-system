/**
 * CitationMark — 将 [KB1]、[WEB1] 渲染为可点击引用的 TipTap Mark
 *
 * 用法：
 *   import { CitationMark } from "@/components/consult/editor/CitationMark";
 *
 *   编辑器扩展：
 *   extensions: [StarterKit, CitationMark, ...]
 *
 *   初始内容（JSON）：
 *   {
 *     type: "text",
 *     text: "[KB1]",
 *     marks: [{ type: "citation", attrs: { id: "KB1" } }],
 *   }
 *
 *   光标处插入：
 *   editor.chain().focus().insertContent([
 *     { type: "text", text: "[KB1]", marks: [{ type: "citation", attrs: { id: "KB1" } }] },
 *   ]).run()
 */
import { Mark, markPasteRule, markInputRule } from "@tiptap/react";

export interface CitationMarkOptions {
  HTMLAttributes?: Record<string, unknown>;
}

export const CitationMark = Mark.create<CitationMarkOptions>({
  name: "citation",

  addOptions() {
    return {
      HTMLAttributes: {},
    };
  },

  parseHTML() {
    return [
      {
        tag: "span[data-citation]",
        getAttrs: (el: string | HTMLElement) => {
          if (typeof el === "string") {
            // match against innerHTML — skip if just "citation" (bare tag name)
            if (/^\[(KB|WEB)\d+\]$/.test(el)) return false;
            return false;
          }
          const id = el.getAttribute("data-citation");
          if (!id) return false;
          return { id };
        },
      },
    ];
  },

  renderHTML({ mark }) {
    const id = mark.attrs.id as string;
    return [
      "span",
      {
        "data-citation": id,
        class: "citation-ref",
        title: `查看引用 ${id}`,
      },
      0, // render children (the text content inside the mark)
    ];
  },

  addAttributes() {
    return {
      id: {
        default: null,
        parseHTML: (el: HTMLElement) => el.getAttribute("data-citation"),
        renderHTML: (attrs: Record<string, unknown>) => {
          if (!attrs.id) return {};
          return { "data-citation": attrs.id as string };
        },
      },
      // Citation payload — persisted through save/load cycle
      kind: { default: null },
      title: { default: null },
      bodyMarkdown: { default: null },
      score: { default: null },
      documentName: { default: null },
      datasetId: { default: null },
      documentId: { default: null },
    };
  },

  addPasteRules() {
    return [
      markPasteRule({
        find: /\[(KB\d+)\]/g,
        type: this.type,
        getAttributes: (match: RegExpExecArray) => ({
          id: match[1],
        }),
      }),
      markPasteRule({
        find: /\[(WEB\d+)\]/g,
        type: this.type,
        getAttributes: (match: RegExpExecArray) => ({
          id: match[1],
        }),
      }),
    ];
  },

  addInputRules() {
    return [
      markInputRule({
        find: /\[(KB\d+)\]$/,
        type: this.type,
        getAttributes: (match: RegExpExecArray) => ({
          id: match[1],
        }),
      }),
      markInputRule({
        find: /\[(WEB\d+)\]$/,
        type: this.type,
        getAttributes: (match: RegExpExecArray) => ({
          id: match[1],
        }),
      }),
    ];
  },
});
