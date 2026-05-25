import type { Editor } from "@tiptap/react";
import {
  Document,
  Packer,
  Paragraph,
  TextRun,
  HeadingLevel,
  AlignmentType,
  Table as DocxTable,
  TableRow,
  TableCell,
  WidthType,
} from "docx";
import { saveAs } from "file-saver";

// ==================== Types ====================

interface TipTapJSONNode {
  type: string;
  attrs?: Record<string, unknown>;
  content?: TipTapJSONNode[];
  text?: string;
  marks?: Array<{ type: string; attrs?: Record<string, unknown> }>;
}

// ==================== Helpers ====================

function extractPlainText(node: TipTapJSONNode): string {
  if (typeof node.text === "string") return node.text;
  if (node.content) return node.content.map(extractPlainText).join("");
  return "";
}

function parsePxSize(value: string | undefined, fallback = 24): number {
  if (!value || value === "default") return fallback;
  const px = parseInt(value.replace("px", ""), 10);
  if (isNaN(px)) return fallback;
  return Math.round(px * 2); // px → half-points
}

function parseFont(value: string | undefined, fallback = "SimSun"): string {
  if (!value || value === "default") return fallback;
  return value.split(",")[0].trim();
}

// ==================== Converters ====================

function convertTextNode(node: TipTapJSONNode): TextRun {
  // Gather formatting from marks
  let bold = false;
  let italics = false;
  let underline: Record<string, unknown> | undefined;
  let strike = false;
  let color: string | undefined;
  let font = "SimSun";
  let size = 24; // 12pt default

  if (node.marks) {
    for (const mark of node.marks) {
      switch (mark.type) {
        case "bold":
          bold = true;
          break;
        case "italic":
          italics = true;
          break;
        case "underline":
          underline = {};
          break;
        case "strike":
          strike = true;
          break;
        case "textStyle": {
          const a = mark.attrs ?? {};
          if (a.color && a.color !== "#000000")
            color = (a.color as string).replace("#", "");
          font = parseFont(a.fontFamily as string | undefined, "SimSun");
          size = parsePxSize(a.fontSize as string | undefined, 24);
          break;
        }
      }
    }
  }

  return new TextRun({
    text: extractPlainText(node),
    bold,
    italics,
    underline,
    strike,
    color,
    font,
    size,
  });
}

function convertParagraph(node: TipTapJSONNode): Paragraph {
  const children: TextRun[] = [];

  if (node.content) {
    for (const child of node.content) {
      if (child.type === "text") {
        children.push(convertTextNode(child));
      } else if (child.type === "hardBreak") {
        children.push(new TextRun({ break: 1 }));
      }
    }
  }

  if (children.length === 0) {
    children.push(new TextRun({ text: "", font: "SimSun", size: 24 }));
  }

  // Alignment
  const textAlign = node.attrs?.textAlign as string | undefined;
  let alignment: (typeof AlignmentType)[keyof typeof AlignmentType] =
    AlignmentType.BOTH;
  if (textAlign === "left") alignment = AlignmentType.START;
  else if (textAlign === "center") alignment = AlignmentType.CENTER;
  else if (textAlign === "right") alignment = AlignmentType.END;

  return new Paragraph({
    children,
    alignment,
    indent: { firstLine: 480 }, // 2em = 480 twips
    spacing: { line: 420 }, // 1.75 * 240 = 420 twips
  });
}

function convertTable(node: TipTapJSONNode): DocxTable {
  const rows: TableRow[] = [];

  if (node.content) {
    for (const row of node.content) {
      if (row.type !== "tableRow" || !row.content) continue;
      const cells: TableCell[] = [];

      for (const cell of row.content) {
        if (cell.type !== "tableCell" || !cell.content) continue;
        const paragraphs = cell.content
          .filter((c) => c.type === "paragraph")
          .map((c) => convertParagraph(c));

        cells.push(
          new TableCell({
            children:
              paragraphs.length > 0
                ? paragraphs
                : [new Paragraph({ children: [] })],
            width: {
              size: 100 / row.content.length,
              type: WidthType.PERCENTAGE,
            },
          })
        );
      }

      rows.push(new TableRow({ children: cells }));
    }
  }

  return new DocxTable({
    rows,
    width: { size: 100, type: WidthType.PERCENTAGE },
  });
}

// ==================== Main Converter ====================

function convertTipTapToDocx(
  doc: TipTapJSONNode
): (Paragraph | DocxTable)[] {
  const elements: (Paragraph | DocxTable)[] = [];

  if (!doc.content) return elements;

  for (const node of doc.content) {
    switch (node.type) {
      case "heading": {
        const level = (node.attrs?.level as number) || 1;
        // TipTap 中 heading 文字已包含序号（如 "1. 章节名"），直接使用
        const displayText = extractPlainText(node);

        if (level === 1) {
          // Article title — centered, 黑体小二加粗 (18pt)
          elements.push(
            new Paragraph({
              children: [
                new TextRun({
                  text: displayText,
                  color: "000000",
                  font: "SimHei",
                  size: 36,
                  bold: true,
                }),
              ],
              heading: HeadingLevel.TITLE,
              alignment: AlignmentType.CENTER,
              spacing: { after: 400 },
            })
          );
        } else if (level === 2) {
          // Level-1 chapter — 黑体三号 (16pt)
          elements.push(
            new Paragraph({
              children: [
                new TextRun({
                  text: displayText,
                  color: "000000",
                  font: "SimHei",
                  size: 32,
                }),
              ],
              heading: HeadingLevel.HEADING_1,
              spacing: { before: 240, after: 120 },
            })
          );
        } else if (level === 3) {
          // Level-2 — 黑体小三 (15pt)
          elements.push(
            new Paragraph({
              children: [
                new TextRun({
                  text: displayText,
                  color: "000000",
                  font: "SimHei",
                  size: 30,
                }),
              ],
              heading: HeadingLevel.HEADING_2,
              spacing: { before: 240, after: 120 },
            })
          );
        } else {
          // Level-3+ — SimHei 14pt
          elements.push(
            new Paragraph({
              children: [
                new TextRun({
                  text: displayText,
                  color: "000000",
                  font: "SimHei",
                  size: 28,
                }),
              ],
              heading: HeadingLevel.HEADING_3,
              spacing: { before: 240, after: 120 },
            })
          );
        }
        break;
      }

      case "paragraph":
        elements.push(convertParagraph(node));
        break;

      case "table":
        elements.push(convertTable(node));
        break;

      // Skip other node types (e.g. horizontalRule, etc.)
    }
  }

  return elements;
}

// ==================== Public API ====================

export async function exportToWord(
  editor: Editor | null,
  docTitle: string
): Promise<void> {
  if (!editor) throw new Error("编辑器未初始化");

  const docJSON = editor.getJSON() as TipTapJSONNode;
  const elements = convertTipTapToDocx(docJSON);

  if (elements.length === 0) throw new Error("文档内容为空");

  const doc = new Document({
    sections: [{ properties: {}, children: elements }],
  });

  const blob = await Packer.toBlob(doc);
  const fileName = `${docTitle || "文档"}_${
    new Date().toISOString().split("T")[0]
  }.docx`;
  saveAs(blob, fileName);
}
