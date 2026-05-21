import type { Descendant } from "slate";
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
import { toast } from "sonner";

// ==================== Types ====================

interface SlateNode {
  type?: string;
  text?: string;
  bold?: boolean;
  italic?: boolean;
  underline?: boolean;
  strikethrough?: boolean;
  fontFamily?: string;
  fontSize?: string;
  color?: string;
  align?: string;
  textIndent?: string;
  lineHeight?: string;
  title?: string;
  levelText?: string;
  children?: SlateNode[];
}

// ==================== Convert Slate → Docx ====================

function convertTextNode(node: SlateNode): TextRun {
  const options: Record<string, unknown> = {};

  if (node.text !== undefined) {
    options.text = node.text || "";
  }
  if (node.bold) options.bold = true;
  if (node.italic) options.italics = true;
  if (node.underline) options.underline = {};
  if (node.strikethrough) options.strike = true;
  if (node.color && node.color !== "#000000") {
    options.color = node.color.replace("#", "");
  }

  if (node.fontFamily && node.fontFamily !== "default") {
    options.font = node.fontFamily.split(",")[0].trim();
  } else {
    options.font = "SimSun";
  }

  if (node.fontSize && node.fontSize !== "default") {
    const size = parseInt(node.fontSize.replace("px", ""), 10);
    options.size = !isNaN(size) ? Math.round(size * 2) : 24; // docx half-points
  } else {
    options.size = 24;
  }

  return new TextRun(options as ConstructorParameters<typeof TextRun>[0]);
}

function convertParagraph(node: SlateNode): Paragraph {
  const children: TextRun[] = [];

  const extractText = (n: SlateNode) => {
    if (n.text !== undefined) {
      children.push(convertTextNode(n));
    } else if (n.children && Array.isArray(n.children)) {
      n.children.forEach((child) => extractText(child));
    }
  };

  extractText(node);

  if (children.length === 0) {
    children.push(new TextRun({ text: "" }));
  }

  const opts: Record<string, unknown> = { children };

  if (node.align) {
    switch (node.align) {
      case "center":
        opts.alignment = AlignmentType.CENTER;
        break;
      case "right":
        opts.alignment = AlignmentType.RIGHT;
        break;
      case "justify":
        opts.alignment = AlignmentType.JUSTIFIED;
        break;
      default:
        opts.alignment = AlignmentType.LEFT;
    }
  }

  // First-line indent: default 2em = 480 twips
  let firstLineIndent = 480;
  if (node.textIndent) {
    const val = parseFloat(node.textIndent.replace(/em|px/, ""));
    if (!isNaN(val)) {
      if (node.textIndent.includes("em")) {
        firstLineIndent = Math.round(val * 240);
      } else if (node.textIndent.includes("px")) {
        firstLineIndent = Math.round(val * 15);
      }
    }
  }
  opts.indent = { firstLine: firstLineIndent };

  if (node.lineHeight) {
    const lh = parseFloat(node.lineHeight);
    if (!isNaN(lh)) {
      opts.spacing = { line: Math.round(lh * 240), lineRule: "auto" };
    }
  }

  return new Paragraph(opts as ConstructorParameters<typeof Paragraph>[0]);
}

function convertTable(node: SlateNode): DocxTable {
  const rows: TableRow[] = [];

  if (node.children && Array.isArray(node.children)) {
    node.children.forEach((rowNode) => {
      const cells: TableCell[] = [];

      if (rowNode.children && Array.isArray(rowNode.children)) {
        rowNode.children.forEach((cellNode) => {
          const cellParagraphs: Paragraph[] = [];

          if (cellNode.children && Array.isArray(cellNode.children)) {
            cellNode.children.forEach((child) => {
              if (child.type === "paragraph") {
                cellParagraphs.push(convertParagraph(child));
              }
            });
          }

          if (cellParagraphs.length === 0) {
            cellParagraphs.push(
              new Paragraph({ children: [new TextRun({ text: "" })] })
            );
          }

          cells.push(
            new TableCell({
              children: cellParagraphs,
              width: {
                size: 100 / (rowNode.children?.length || 1),
                type: WidthType.PERCENTAGE,
              },
            })
          );
        });
      }

      rows.push(new TableRow({ children: cells }));
    });
  }

  return new DocxTable({
    rows,
    width: { size: 100, type: WidthType.PERCENTAGE },
  });
}

// ==================== Main Export Function ====================

export function convertSlateToDocx(nodes: Descendant[]): (Paragraph | DocxTable)[] {
  const docxElements: (Paragraph | DocxTable)[] = [];

  nodes.forEach((node) => {
    const n = node as SlateNode;
    switch (n.type) {
      case "heading-title":
        docxElements.push(
          new Paragraph({
            children: [
              new TextRun({
                text: n.title || "",
                color: "000000",
                font: "KaiTi",
                size: 48,
              }),
            ],
            heading: HeadingLevel.TITLE,
            alignment: AlignmentType.CENTER,
            spacing: { after: 400 },
          })
        );
        break;

      case "heading-one":
        docxElements.push(
          new Paragraph({
            children: [
              new TextRun({
                text: n.levelText
                  ? `${n.levelText} ${n.title || ""}`
                  : n.title || "",
                color: "000000",
                font: "SimHei",
                size: 36,
              }),
            ],
            heading: HeadingLevel.HEADING_1,
            spacing: { before: 240, after: 120 },
          })
        );
        break;

      case "heading-two":
        docxElements.push(
          new Paragraph({
            children: [
              new TextRun({
                text: n.levelText
                  ? `${n.levelText} ${n.title || ""}`
                  : n.title || "",
                color: "000000",
                font: "SimHei",
                size: 30,
              }),
            ],
            heading: HeadingLevel.HEADING_2,
            spacing: { before: 240, after: 120 },
          })
        );
        break;

      case "heading-three":
        docxElements.push(
          new Paragraph({
            children: [
              new TextRun({
                text: n.levelText
                  ? `${n.levelText} ${n.title || ""}`
                  : n.title || "",
                color: "000000",
                font: "SimHei",
                size: 28,
              }),
            ],
            heading: HeadingLevel.HEADING_3,
            spacing: { before: 240, after: 120 },
          })
        );
        break;

      case "paragraph":
        docxElements.push(convertParagraph(n));
        break;

      case "table":
        docxElements.push(convertTable(n));
        break;

      default:
        if (n.children) {
          docxElements.push(convertParagraph(n));
        }
        break;
    }
  });

  return docxElements;
}

export async function handleExportToWord(
  editorValue: Descendant[],
  basicTitle: string
): Promise<void> {
  try {
    if (!editorValue || editorValue.length === 0) {
      toast.warning("文档内容为空，无法导出");
      return;
    }

    const loadingToast = toast.loading("正在生成 Word 文档...");

    const docxElements = convertSlateToDocx(editorValue);

    const doc = new Document({
      sections: [
        {
          properties: {},
          children: docxElements,
        },
      ],
    });

    const blob = await Packer.toBlob(doc);
    const fileName = `${basicTitle || "文档"}_${new Date().toISOString().split("T")[0]}.docx`;
    saveAs(blob, fileName);

    toast.dismiss(loadingToast);
    toast.success("导出成功！");
  } catch {
    toast.error("导出失败，请稍后重试");
  }
}
