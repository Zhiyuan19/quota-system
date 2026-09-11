/**
 * Univer 实例工厂 — 供 BudgetWorkbook 复用。
 *
 * 依赖版本（pnpm add 时锁定，升级前需回归 Task 2 的验收）:
 *   @univerjs/core@0.25.1
 *   @univerjs/preset-sheets-core@0.25.1
 *
 * ⚠️ 刻意不使用 @univerjs/presets：它直接依赖 preset-sheets-advanced /
 *    preset-sheets-collaboration / preset-docs-advanced / preset-docs-collaboration，
 *    会拉进 27 个 @univerjs-pro/* 包（其中 @univerjs-pro/license 无 SPDX license 字段）。
 *    本项目只用 OSS 包，故下面是 @univerjs/presets 之 createUniver 的等价手写实现。
 */
import { LocaleType, Univer } from '@univerjs/core';
import { FUniver } from '@univerjs/core/lib/facade';
import { UniverSheetsCorePreset } from '@univerjs/preset-sheets-core';
import UniverPresetSheetsCoreZhCN from '@univerjs/preset-sheets-core/locales/zh-CN';
import '@univerjs/preset-sheets-core/lib/index.css';

/**
 * 在给定容器上创建 Univer 实例。
 *
 * 与 @univerjs/presets 的 createUniver 等价，但只依赖 OSS 包。
 * @param {HTMLElement} container 挂载节点（必须已有确定尺寸）
 * @param {object} snapshotUniverData IWorkbookData
 * @returns {{ univer: object, univerAPI: object }} 调用方负责在卸载时 dispose()
 */
export function createUniverInstance(container, snapshotUniverData) {
  const preset = UniverSheetsCorePreset({ container });

  const univer = new Univer({
    locale: LocaleType.ZH_CN,
    locales: {
      [LocaleType.ZH_CN]: UniverPresetSheetsCoreZhCN,
    },
  });

  // IPreset.plugins 的元素是联合类型（@univerjs/preset-sheets-core/lib/types/types.d.ts）：
  //   PluginCtor             —— 无配置的插件
  //   [PluginCtor, options]  —— 带配置的插件
  // 两种形态在同一个数组里混用，故不能直接解构。同一 ctor 只注册一次。
  const seen = new Set();
  for (const entry of preset.plugins) {
    const [ctor, options] = Array.isArray(entry) ? entry : [entry, undefined];
    if (seen.has(ctor)) continue;
    seen.add(ctor);
    univer.registerPlugin(ctor, options);
  }

  const univerAPI = FUniver.newAPI(univer);
  univerAPI.createWorkbook(snapshotUniverData);

  return { univer, univerAPI };
}

/** 销毁实例，释放 canvas 与事件监听 */
export function disposeUniver(univer) {
  if (univer && typeof univer.dispose === 'function') {
    univer.dispose();
  }
}
