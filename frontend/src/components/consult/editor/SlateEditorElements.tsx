"use client";

import React, { useCallback } from "react";
import type { RenderElementProps, RenderLeafProps } from "slate-react";

// ==================== Slate Type Extensions ====================

interface SlateElement {
  type: string;
  align?: "left" | "center" | "right" | "justify";
  textIndent?: string;
  lineHeight?: string;
  id?: string;
  title?: string;
  levelText?: string;
  level?: number;
  header?: boolean;
  children: SlateDescendant[];
}

interface SlateDescendant {
  type?: string;
  text?: string;
  bold?: boolean;
  italic?: boolean;
  underline?: boolean;
  strikethrough?: boolean;
  fontFamily?: string;
  fontSize?: string;
  color?: string;
  children?: SlateDescendant[];
  [key: string]: unknown;
}

interface SlateLeaf extends SlateDescendant {
  text: string;
}

// ==================== Paragraph Element ====================

export const ParagraphElement: React.FC<RenderElementProps> = ({
  attributes,
  children,
  element,
}) => {
  const el = element as unknown as SlateElement;
  return (
    <p
      {...attributes}
      className="mb-4"
      style={{
        textAlign: el.align || "left",
        textIndent: el.textIndent || "0",
        lineHeight: el.lineHeight || "1.5",
      }}
    >
      {children}
    </p>
  );
};

// ==================== Article Title Element (Void) ====================

export const ArticleTitleElement: React.FC<RenderElementProps> = ({
  attributes,
  children,
  element,
}) => {
  const el = element as unknown as SlateElement;
  return (
    <div
      {...attributes}
      contentEditable={false}
      suppressContentEditableWarning
      className="select-none text-center"
    >
      <h2
        className="my-0 mb-3 text-center text-[28px] font-bold"
        data-article-title="true"
      >
        {el.title || ""}
      </h2>
      <span className="sr-only">{children}</span>
    </div>
  );
};

// ==================== Heading Element (Void) ====================

interface HeadingElementProps extends RenderElementProps {
  headingRefs: React.MutableRefObject<Map<string, HTMLElement>>;
  onScrollToSection: (sectionId: string) => void;
}

export const HeadingElement: React.FC<HeadingElementProps> = ({
  attributes,
  children,
  element,
  headingRefs,
  onScrollToSection,
}) => {
  const el = element as unknown as SlateElement;
  const Tag = el.level === 1 ? "h3" : el.level === 2 ? "h4" : "h5";

  const setRef = useCallback(
    (node: HTMLElement | null) => {
      if (!el.id) return;
      if (node) {
        headingRefs.current.set(el.id, node);
      } else {
        headingRefs.current.delete(el.id);
      }
    },
    [el.id, headingRefs],
  );

  return (
    <div
      {...attributes}
      contentEditable={false}
      suppressContentEditableWarning
      className="select-none"
      onMouseDown={(e) => {
        e.preventDefault();
        e.stopPropagation();
      }}
    >
      <Tag
        ref={setRef}
        data-section-id={el.id}
        className={`cursor-pointer font-semibold select-none ${
          el.level === 1 ? "text-lg" : el.level === 2 ? "text-base" : "text-sm"
        }`}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          if (el.id) onScrollToSection(el.id);
        }}
        onMouseDown={(e) => {
          e.preventDefault();
          e.stopPropagation();
        }}
      >
        {el.levelText
          ? `${el.levelText} ${el.title || "未命名标题"}`
          : el.title || "未命名标题"}
      </Tag>
      <span className="sr-only">{children}</span>
    </div>
  );
};

// ==================== Table Elements ====================

export const TableElement: React.FC<RenderElementProps> = ({
  attributes,
  children,
}) => (
  <table {...attributes} className="mb-4 w-full border-collapse border">
    <tbody>{children}</tbody>
  </table>
);

export const TableRowElement: React.FC<RenderElementProps> = ({
  attributes,
  children,
}) => (
  <tr {...attributes} className="border">
    {children}
  </tr>
);

export const TableCellElement: React.FC<RenderElementProps> = ({
  attributes,
  children,
  element,
}) => {
  const el = element as unknown as SlateElement;
  const Tag = el.header ? "th" : "td";
  return (
    <Tag
      {...attributes}
      className={`border px-2 py-1 ${el.header ? "bg-muted font-semibold" : ""}`}
    >
      {children}
    </Tag>
  );
};

// ==================== renderLeaf ====================

export function renderLeaf(props: RenderLeafProps) {
  const { attributes, children, leaf } = props;
  const lf = leaf as SlateLeaf;
  let content: React.ReactNode = children;

  if (lf.bold) content = <strong>{content}</strong>;
  if (lf.italic) content = <em>{content}</em>;
  if (lf.underline) content = <u>{content}</u>;
  if (lf.strikethrough) content = <del>{content}</del>;

  const style: React.CSSProperties = {};
  if (lf.fontFamily && lf.fontFamily !== "default")
    style.fontFamily = lf.fontFamily;
  if (lf.fontSize && lf.fontSize !== "default") style.fontSize = lf.fontSize;
  if (lf.color) style.color = lf.color;

  return (
    <span {...attributes} style={style}>
      {content}
    </span>
  );
}

// ==================== renderElement Factory ====================

interface RenderElementOptions {
  headingRefs: React.MutableRefObject<Map<string, HTMLElement>>;
  onScrollToSection: (sectionId: string) => void;
}

export function createRenderElement({
  headingRefs,
  onScrollToSection,
}: RenderElementOptions) {
  return function renderElement(props: RenderElementProps) {
    const el = props.element as unknown as SlateElement;
    switch (el.type) {
      case "heading-title":
        return <ArticleTitleElement {...props} />;
      case "heading-one":
      case "heading-two":
      case "heading-three":
        return (
          <HeadingElement
            {...props}
            headingRefs={headingRefs}
            onScrollToSection={onScrollToSection}
          />
        );
      case "table":
        return <TableElement {...props} />;
      case "table-row":
        return <TableRowElement {...props} />;
      case "table-cell":
        return <TableCellElement {...props} />;
      case "paragraph":
      default:
        return <ParagraphElement {...props} />;
    }
  };
}
