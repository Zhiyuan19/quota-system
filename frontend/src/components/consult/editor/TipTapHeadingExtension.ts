import Heading from "@tiptap/extension-heading";

/**
 * Extended Heading that stores custom attributes:
 * - levelText: the section numbering (e.g. "1.", "1.1.")
 * - sectionId: the catalog section ID for sidebar scroll navigation
 */
export const CustomHeading = Heading.extend({
  addAttributes() {
    return {
      ...this.parent?.(),
      levelText: {
        default: null,
        parseHTML: (element) => element.getAttribute("data-level-text"),
        renderHTML: (attributes: Record<string, unknown>) => {
          if (!attributes.levelText) return {};
          return { "data-level-text": attributes.levelText as string };
        },
      },
      sectionId: {
        default: null,
        parseHTML: (element) => element.getAttribute("data-section-id"),
        renderHTML: (attributes: Record<string, unknown>) => {
          if (!attributes.sectionId) return {};
          return { "data-section-id": attributes.sectionId as string };
        },
      },
      assignee: {
        default: null,
        parseHTML: (element) => element.getAttribute("data-assignee"),
        renderHTML: (attributes: Record<string, unknown>) => {
          if (!attributes.assignee) return {};
          return { "data-assignee": attributes.assignee as string };
        },
      },
    };
  },
});

export default CustomHeading;
