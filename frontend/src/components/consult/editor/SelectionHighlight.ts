/**
 * SelectionHighlight — 持久化选区高亮 TipTap 扩展
 *
 * 当编辑器失焦时（例如用户点击 AI 助手输入框），浏览器的选中高亮会消失。
 * 此扩展通过 ProseMirror Decoration 在选中范围内叠加一层独立于焦点状态的样式，
 * 让用户始终能看到当前选中了哪些文字。
 *
 * 直接从 state.selection 读取选区范围，无需外部 ref。
 */
import { Extension } from "@tiptap/react";
import { Plugin } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

export const SelectionHighlight = Extension.create({
  name: "selectionHighlight",

  addProseMirrorPlugins() {
    return [
      new Plugin({
        props: {
          decorations(state) {
            const { from, to } = state.selection;
            if (from === to) return DecorationSet.empty;

            const deco = Decoration.inline(from, to, {
              class: "persistent-selection-highlight",
            });
            return DecorationSet.create(state.doc, [deco]);
          },
        },
      }),
    ];
  },
});
