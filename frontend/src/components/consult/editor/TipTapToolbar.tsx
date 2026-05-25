"use client";

import { useState, useEffect, useCallback } from "react";
import type { Editor } from "@tiptap/react";
import {
  Bold,
  Italic,
  Underline as UnderlineIcon,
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
import AIAssistant from "./AIAssistant";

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
  { label: "32px", value: "32px" },
  { label: "36px", value: "36px" },
  { label: "42px", value: "42px" },
  { label: "48px", value: "48px" },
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

// ==================== Toolbar Divider ====================

function ToolbarDivider() {
  return <div className="mx-1 h-6 w-px bg-border" />;
}

// ==================== Main Toolbar ====================

interface TipTapToolbarProps {
  editor: Editor;
  projectId?: string;
  datasetId?: string;
}

export default function TipTapToolbar({ editor, projectId, datasetId }: TipTapToolbarProps) {
  const [tableOpen, setTableOpen] = useState(false);
  const [tableRows, setTableRows] = useState(3);
  const [tableCols, setTableCols] = useState(3);
  const [colorOpen, setColorOpen] = useState(false);

  // Track text style state via editor events to keep Select values in sync
  // even when editor loses focus from shadcn Select interaction
  const [fontFamily, setFontFamily] = useState("default");
  const [fontSize, setFontSize] = useState("default");
  const [color, setColor] = useState("#000000");

  const updateStyleState = useCallback(() => {
    const attrs = editor.getAttributes("textStyle");
    setFontFamily((attrs.fontFamily as string) || "default");
    setFontSize((attrs.fontSize as string) || "default");
    setColor((attrs.color as string) || "#000000");
  }, [editor]);

  useEffect(() => {
    updateStyleState();
    editor.on("selectionUpdate", updateStyleState);
    editor.on("transaction", updateStyleState);
    return () => {
      editor.off("selectionUpdate", updateStyleState);
      editor.off("transaction", updateStyleState);
    };
  }, [editor, updateStyleState]);

  const insertTable = () => {
    editor
      .chain()
      .focus()
      .insertTable({ rows: tableRows, cols: tableCols, withHeaderRow: true })
      .run();
    setTableOpen(false);
    setTableRows(3);
    setTableCols(3);
  };

  return (
    <div className="flex flex-wrap items-center gap-0.5 rounded-t-xl border border-b-0 bg-card px-2 py-1.5">
      {/* Text formatting */}
      <Button
        variant="ghost"
        size="icon"
        className={cn("h-8 w-8", editor.isActive("bold") && "bg-muted")}
        title="加粗"
        onMouseDown={(e) => {
          e.preventDefault();
          editor.chain().focus().toggleBold().run();
        }}
      >
        <Bold className="h-4 w-4" />
      </Button>

      <Button
        variant="ghost"
        size="icon"
        className={cn("h-8 w-8", editor.isActive("italic") && "bg-muted")}
        title="斜体"
        onMouseDown={(e) => {
          e.preventDefault();
          editor.chain().focus().toggleItalic().run();
        }}
      >
        <Italic className="h-4 w-4" />
      </Button>

      <Button
        variant="ghost"
        size="icon"
        className={cn("h-8 w-8", editor.isActive("underline") && "bg-muted")}
        title="下划线"
        onMouseDown={(e) => {
          e.preventDefault();
          editor.chain().focus().toggleUnderline().run();
        }}
      >
        <UnderlineIcon className="h-4 w-4" />
      </Button>

      <Button
        variant="ghost"
        size="icon"
        className={cn("h-8 w-8", editor.isActive("strike") && "bg-muted")}
        title="删除线"
        onMouseDown={(e) => {
          e.preventDefault();
          editor.chain().focus().toggleStrike().run();
        }}
      >
        <Strikethrough className="h-4 w-4" />
      </Button>

      <ToolbarDivider />

      {/* Font family */}
      <Select
        value={fontFamily}
        onValueChange={(v) => {
          editor.chain().focus();
          if (v === "default") {
            editor.commands.unsetFontFamily();
            editor.commands.removeEmptyTextStyle();
          } else {
            editor.commands.setFontFamily(v);
          }
          editor.commands.blur();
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

      <ToolbarDivider />

      {/* Font size */}
      <Select
        value={fontSize}
        onValueChange={(v) => {
          editor.chain().focus();
          if (v === "default") {
            editor.commands.unsetFontSize();
            editor.commands.removeEmptyTextStyle();
          } else {
            editor.commands.setFontSize(v);
          }
          editor.commands.blur();
        }}
      >
        <SelectTrigger className="h-8 w-[80px] text-xs">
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

      <ToolbarDivider />

      {/* Alignment */}
      <div className="flex items-center rounded-md border">
        {(["left", "center", "right"] as const).map((align) => {
          const Icon =
            align === "left"
              ? AlignLeft
              : align === "center"
                ? AlignCenter
                : AlignRight;
          const isActive = editor.isActive({ textAlign: align });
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
                editor.chain().focus().setTextAlign(align).run();
              }}
            >
              <Icon className="h-4 w-4" />
            </Button>
          );
        })}
      </div>

      <ToolbarDivider />

      {/* Color */}
      <Popover open={colorOpen} onOpenChange={setColorOpen}>
        <PopoverTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            className="h-8 w-8"
            title="文字颜色"
          >
            <Palette
              className="h-4 w-4"
              style={{ color: color !== "#000000" ? color : undefined }}
            />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-56 p-2" align="start">
          <div className="grid grid-cols-8 gap-1">
            {COLORS.map((c) => (
              <button
                key={c}
                type="button"
                className={cn(
                  "h-6 w-6 rounded border-2 transition-all",
                  color === c
                    ? "border-primary"
                    : "border-transparent"
                )}
                style={{ backgroundColor: c }}
                onMouseDown={(e) => {
                  e.preventDefault();
                  if (c === "#000000") {
                    editor.chain().focus().unsetColor().run();
                  } else {
                    editor.chain().focus().setColor(c).run();
                  }
                  setColorOpen(false);
                }}
              />
            ))}
          </div>
        </PopoverContent>
      </Popover>

      <ToolbarDivider />

      {/* Insert table */}
      <Button
        variant="ghost"
        size="icon"
        className="h-8 w-8"
        title="插入表格"
        onClick={() => setTableOpen(true)}
      >
        <Table2 className="h-4 w-4" />
      </Button>

      <ToolbarDivider />

      {/* AI Writing */}
      <AIAssistant editor={editor} projectId={projectId} datasetId={datasetId} />

      <Dialog open={tableOpen} onOpenChange={setTableOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>插入表格</DialogTitle>
          </DialogHeader>
          <div className="space-y-4">
            <div className="space-y-2">
              <Label>行数</Label>
              <Input
                type="number"
                value={tableRows}
                min={1}
                max={20}
                onChange={(e) => setTableRows(Number(e.target.value) || 3)}
              />
            </div>
            <div className="space-y-2">
              <Label>列数</Label>
              <Input
                type="number"
                value={tableCols}
                min={1}
                max={20}
                onChange={(e) => setTableCols(Number(e.target.value) || 3)}
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setTableOpen(false)}>
              取消
            </Button>
            <Button onClick={insertTable}>插入</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
