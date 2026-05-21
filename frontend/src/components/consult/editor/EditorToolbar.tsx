"use client";

import { useState } from "react";
import { useSlate } from "slate-react";
import { Editor, Transforms, Element as SlateElement, Path } from "slate";
import type { BaseEditor } from "slate";
import {
  Bold,
  Italic,
  Underline,
  Strikethrough,
  AlignLeft,
  AlignCenter,
  AlignRight,
  Table2,
  Palette,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { cn } from "@/lib/utils";

// ==================== Slate Helpers ====================

const isFormatActive = (editor: BaseEditor, format: string): boolean => {
  const marks = Editor.marks(editor);
  return marks ? !!(marks as Record<string, unknown>)[format] : false;
};

const toggleFormat = (editor: BaseEditor, format: string): void => {
  if (isFormatActive(editor, format)) {
    Editor.removeMark(editor, format);
  } else {
    Editor.addMark(editor, format, true);
  }
};

const getParagraphElement = (
  editor: BaseEditor
): { node: SlateElement; path: Path } | null => {
  const { selection } = editor;
  if (!selection) return null;
  const [match] = Array.from(
    Editor.nodes(editor, {
      at: selection,
      match: (n) =>
        !Editor.isEditor(n) && (n as SlateElement).type === "paragraph",
    })
  );
  return match ? { node: match[0] as SlateElement, path: match[1] } : null;
};

// ==================== Constants ====================

const FONT_FAMILIES = [
  { label: "默认字体", value: "default" },
  { label: "宋体", value: "SimSun, serif" },
  { label: "黑体", value: "SimHei, sans-serif" },
  { label: "微软雅黑", value: "Microsoft YaHei, sans-serif" },
  { label: "Arial", value: "Arial, sans-serif" },
  { label: "Times New Roman", value: "Times New Roman, serif" },
];

const FONT_SIZES = [
  { label: "默认", value: "default" },
  { label: "12px", value: "12px" },
  { label: "14px", value: "14px" },
  { label: "16px", value: "16px" },
  { label: "18px", value: "18px" },
  { label: "20px", value: "20px" },
  { label: "24px", value: "24px" },
  { label: "28px", value: "28px" },
];

const COLORS = [
  "#000000",
  "#404040",
  "#808080",
  "#C0C0C0",
  "#FF0000",
  "#FF8000",
  "#800000",
  "#008000",
];

// ==================== Format Buttons ====================

function FormatButton({
  format,
  icon: Icon,
  title,
}: {
  format: string;
  icon: React.ComponentType<{ className?: string }>;
  title: string;
}) {
  const editor = useSlate();
  const active = isFormatActive(editor, format);

  return (
    <Button
      variant="ghost"
      size="icon"
      className={cn("h-8 w-8", active && "bg-muted text-foreground")}
      title={title}
      onMouseDown={(e) => {
        e.preventDefault();
        toggleFormat(editor, format);
      }}
    >
      <Icon className="h-4 w-4" />
    </Button>
  );
}

// ==================== Font Family ====================

function FontFamilyControl() {
  const editor = useSlate();
  const marks = Editor.marks(editor) as Record<string, unknown> | null;
  const current = (marks?.fontFamily as string) || "default";

  return (
    <Select
      value={current}
      onValueChange={(v) => {
        if (!editor.selection) return;
        if (v === "default") {
          Editor.removeMark(editor, "fontFamily");
        } else {
          Editor.addMark(editor, "fontFamily", v);
        }
      }}
    >
      <SelectTrigger className="h-8 w-[110px] text-xs">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {FONT_FAMILIES.map((f) => (
          <SelectItem key={f.value} value={f.value}>
            <span style={{ fontFamily: f.value }}>{f.label}</span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

// ==================== Font Size ====================

function FontSizeControl() {
  const editor = useSlate();
  const marks = Editor.marks(editor) as Record<string, unknown> | null;
  const current = (marks?.fontSize as string) || "default";

  return (
    <Select
      value={current}
      onValueChange={(v) => {
        if (!editor.selection) return;
        if (v === "default") {
          Editor.removeMark(editor, "fontSize");
        } else {
          Editor.addMark(editor, "fontSize", v);
        }
      }}
    >
      <SelectTrigger className="h-8 w-[72px] text-xs">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {FONT_SIZES.map((s) => (
          <SelectItem key={s.value} value={s.value}>
            {s.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

// ==================== Alignment ====================

function AlignmentControl() {
  const editor = useSlate();
  const match = getParagraphElement(editor);
  const current = ((match?.node as Record<string, unknown>)?.align as string) || "left";

  const icons = {
    left: AlignLeft,
    center: AlignCenter,
    right: AlignRight,
  };

  const setAlignment = (align: string) => {
    const { selection } = editor;
    if (!selection) return;
    const para = getParagraphElement(editor);
    if (para) {
      Transforms.setNodes(
        editor,
        { align: align === "left" ? undefined : align } as Partial<SlateElement>,
        { at: para.path }
      );
    }
  };

  return (
    <div className="flex items-center rounded-md border">
      {(["left", "center", "right"] as const).map((align) => {
        const Icon = icons[align];
        const isActive = current === align;
        return (
          <Button
            key={align}
            variant="ghost"
            size="icon"
            className={cn(
              "h-8 w-8 rounded-none first:rounded-l-md last:rounded-r-md",
              isActive && "bg-muted"
            )}
            title={
              align === "left" ? "左对齐" : align === "center" ? "居中" : "右对齐"
            }
            onMouseDown={(e) => {
              e.preventDefault();
              setAlignment(align);
            }}
          >
            <Icon className="h-4 w-4" />
          </Button>
        );
      })}
    </div>
  );
}

// ==================== Color ====================

function ColorControl() {
  const editor = useSlate();
  const marks = Editor.marks(editor) as Record<string, unknown> | null;
  const current = (marks?.color as string) || "#000000";
  const [open, setOpen] = useState(false);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="icon" className="h-8 w-8" title="文字颜色">
          <Palette
            className="h-4 w-4"
            style={{ color: current !== "#000000" ? current : undefined }}
          />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-56 p-2" align="start">
        <div className="grid grid-cols-8 gap-1">
          {COLORS.map((color) => (
            <button
              key={color}
              type="button"
              className={cn(
                "h-6 w-6 rounded border-2 transition-all",
                current === color ? "border-primary" : "border-transparent"
              )}
              style={{ backgroundColor: color }}
              onMouseDown={(e) => {
                e.preventDefault();
                if (!editor.selection) return;
                if (color === "#000000") {
                  Editor.removeMark(editor, "color");
                } else {
                  Editor.addMark(editor, "color", color);
                }
                setOpen(false);
              }}
            />
          ))}
        </div>
      </PopoverContent>
    </Popover>
  );
}

// ==================== Insert Table ====================

function InsertTableButton() {
  const editor = useSlate();
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState(3);
  const [cols, setCols] = useState(3);

  const insertTable = () => {
    const table: Record<string, unknown> = { type: "table", children: [] };

    const headerRow: Record<string, unknown> = {
      type: "table-row",
      children: [],
    };
    for (let i = 0; i < cols; i++) {
      (headerRow.children as Array<Record<string, unknown>>).push({
        type: "table-cell",
        header: true,
        children: [{ text: "" }],
      });
    }
    (table.children as Array<Record<string, unknown>>).push(headerRow);

    for (let i = 0; i < rows - 1; i++) {
      const row: Record<string, unknown> = { type: "table-row", children: [] };
      for (let j = 0; j < cols; j++) {
        (row.children as Array<Record<string, unknown>>).push({
          type: "table-cell",
          header: false,
          children: [{ text: "" }],
        });
      }
      (table.children as Array<Record<string, unknown>>).push(row);
    }

    const { selection } = editor;
    if (selection) {
      const [match] = Array.from(
        Editor.nodes(editor, {
          at: selection,
          match: (n) =>
            !Editor.isEditor(n) && (n as SlateElement).type === "paragraph",
        })
      );
      if (match) {
        const [, path] = match;
        Transforms.insertNodes(editor, table as SlateElement, {
          at: Path.next(path),
        });
        Transforms.insertNodes(
          editor,
          {
            type: "paragraph",
            children: [{ text: "" }],
          } as SlateElement,
          { at: Path.next(path) }
        );
        Transforms.select(editor, Path.next(path));
      } else {
        Transforms.insertNodes(editor, table as SlateElement);
      }
    } else {
      Transforms.insertNodes(editor, table as SlateElement);
      Transforms.insertNodes(editor, {
        type: "paragraph",
        children: [{ text: "" }],
      } as SlateElement);
    }

    setOpen(false);
    setRows(3);
    setCols(3);
  };

  return (
    <>
      <Button
        variant="ghost"
        size="icon"
        className="h-8 w-8"
        title="插入表格"
        onClick={() => setOpen(true)}
      >
        <Table2 className="h-4 w-4" />
      </Button>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>插入表格</DialogTitle>
          </DialogHeader>
          <div className="space-y-4">
            <div className="space-y-2">
              <Label>行数</Label>
              <Input
                type="number"
                value={rows}
                min={1}
                max={20}
                onChange={(e) => setRows(Number(e.target.value) || 3)}
              />
            </div>
            <div className="space-y-2">
              <Label>列数</Label>
              <Input
                type="number"
                value={cols}
                min={1}
                max={20}
                onChange={(e) => setCols(Number(e.target.value) || 3)}
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              取消
            </Button>
            <Button onClick={insertTable}>插入</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

// ==================== Toolbar Divider ====================

function ToolbarDivider() {
  return <div className="mx-1 h-6 w-px bg-border" />;
}

// ==================== Main Toolbar ====================

export default function EditorToolbar() {
  return (
    <div className="flex flex-wrap items-center gap-0.5 rounded-t-xl border border-b-0 bg-card px-2 py-1.5">
      <FormatButton format="bold" icon={Bold} title="加粗" />
      <FormatButton format="italic" icon={Italic} title="斜体" />
      <FormatButton format="underline" icon={Underline} title="下划线" />
      <FormatButton
        format="strikethrough"
        icon={Strikethrough}
        title="删除线"
      />

      <ToolbarDivider />
      <FontFamilyControl />
      <FontSizeControl />

      <ToolbarDivider />
      <AlignmentControl />

      <ToolbarDivider />
      <ColorControl />

      <ToolbarDivider />
      <InsertTableButton />
    </div>
  );
}
