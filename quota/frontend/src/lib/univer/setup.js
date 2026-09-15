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
 *    本项目只用 OSS 包，故下面手写复刻本项目所需的 createUniver 行为
 *    （复刻范围与已知差异见 createUniverInstance 的 docstring）。
 */
import { LocaleType, LogLevel, Univer } from '@univerjs/core';
import { FUniver } from '@univerjs/core/lib/facade';
import { UniverSheetsCorePreset } from '@univerjs/preset-sheets-core';
import UniverPresetSheetsCoreZhCN from '@univerjs/preset-sheets-core/locales/zh-CN';
import '@univerjs/preset-sheets-core/lib/index.css';

/** DEV 观测面：最后一次挂到 window 的那个 facade（仅供下面的清理判断用） */
let devExposedAPI = null;

/**
 * 在给定容器上创建 Univer 实例。
 *
 * 注意：本函数只复刻本项目用到的行为，并非与上游 createUniver 完全等价。
 * 与上游的已知差异：
 *   - 省略 override / collaboration 相关配置
 *   - 插件去重的键与优先级按本项目需要简化
 *   - 已显式传 logLevel=WARN（与上游一致，避免 INFO 日志打到生产 console）
 *   - 传 footer.addSheetButtonConfig.show=false：本页是只读预览，不提供
 *     「新建工作表」入口（上游 createUniver 默认展示该按钮）
 * @param {HTMLElement} container 挂载节点（必须已有确定尺寸）
 * @param {object} snapshotUniverData IWorkbookData
 * DEV 下额外把 facade 挂到 window.__univerAPI（供 E2E 读取；生产构建被 DCE 掉），
 * 多次创建时以最后一次为准。调用方无需处理。
 * @returns {{ univer: object, univerAPI: object }} 调用方负责在卸载时 dispose()
 */
export function createUniverInstance(container, snapshotUniverData) {
  // IUniverSheetsCorePresetConfig 直接 Pick 了 IUniverSheetsUIConfig 的 footer 字段，
  // 该字段会原样传给 UniverSheetsUIPlugin（preset-sheets-core/lib/es/index.js）。
  // 字段与语义见 @univerjs/sheets-ui/lib/types/config/config.d.ts 的
  // IUniverSheetsUIConfig.footer.addSheetButtonConfig.show（@default true）。
  const preset = UniverSheetsCorePreset({
    container,
    footer: { addSheetButtonConfig: { show: false } },
  });

  const univer = new Univer({
    locale: LocaleType.ZH_CN,
    locales: {
      [LocaleType.ZH_CN]: UniverPresetSheetsCoreZhCN,
    },
    // 上游 createUniver 固定传 LogLevel.WARN（=2）；@univerjs/core 默认是 INFO（=3），
    // 不传会让 core 单包内 53 处 INFO 日志打到生产 console。
    logLevel: LogLevel.WARN,
  });

  // IPreset.plugins 的元素是联合类型（@univerjs/preset-sheets-core/lib/types/types.d.ts）：
  //   PluginCtor             —— 无配置的插件
  //   [PluginCtor, options]  —— 带配置的插件
  // 两种形态在同一个数组里混用，故不能直接解构。同一 ctor 只注册一次。
  // 实测（0.25.1）源码数组 13 项 = 5 个非数组（含 1 个会被 preset 自身
  // `.filter(p => !!p)` 滤掉的三元）+ 8 个元组；运行时 12 项 = 4 裸 + 8 元组。
  if (!preset?.plugins?.length) {
    throw new Error(
      'UniverSheetsCorePreset 契约变化: plugins 为空。'
      + '请对照 setup.js 顶部记录的版本号回归 Task 2 的验收。'
    );
  }
  const seen = new Set();
  for (const entry of preset.plugins) {
    const [ctor, options] = Array.isArray(entry) ? entry : [entry, undefined];
    if (typeof ctor !== 'function') {
      throw new Error(
        `UniverSheetsCorePreset 契约变化: 插件项不是 ctor (${String(ctor)})。`
        + '请对照 setup.js 顶部记录的版本号回归 Task 2 的验收。'
      );
    }
    if (seen.has(ctor)) continue;
    seen.add(ctor);
    univer.registerPlugin(ctor, options);
  }

  const univerAPI = FUniver.newAPI(univer);
  univerAPI.createWorkbook(snapshotUniverData);

  // 仅供自动化测试（quota/e2e）读取 facade：读当前选区、读某格的值。DEV-only ——
  // 生产构建把 import.meta.env.DEV 静态替换为 false，整块被消除（spec §8.3 / D11）。
  // 为什么常驻而不是每次临时挂：本项目已多次因"忘记 checkout 还原临时钩子"而险些提交调试代码。
  if (import.meta.env.DEV) {
    devExposedAPI = univerAPI;
    window.__univerAPI = univerAPI;
  }

  return { univer, univerAPI };
}

/** 销毁实例，释放 canvas 与事件监听 */
export function disposeUniver(univer) {
  if (univer && typeof univer.dispose === 'function') {
    univer.dispose();
  }
  // DEV 观测面：只清掉自己挂上去的那个，避免误删"后建实例"的指针
  // （重建顺序是 cleanup(旧) → create(新)，所以在 dispose 时它通常仍指向被销毁的这一个）
  if (import.meta.env.DEV && devExposedAPI === window.__univerAPI) {
    delete window.__univerAPI;
    devExposedAPI = null;
  }
}
