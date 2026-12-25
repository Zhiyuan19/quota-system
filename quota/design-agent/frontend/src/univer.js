/**
 * Univer 实例工厂 —— 与 quota 的预算表在线预览同版本（@univerjs/core 0.25.1 /
 * @univerjs/preset-sheets-core 0.25.1，仅 OSS 包），按 quota/frontend/src/lib/univer/setup.js
 * 的手写 createUniver 逻辑移植，避免引入 @univerjs/presets 带进的 pro 包。
 */
import { LocaleType, LogLevel, Univer } from '@univerjs/core';
import { FUniver } from '@univerjs/core/lib/facade';
import { UniverSheetsCorePreset } from '@univerjs/preset-sheets-core';
import UniverPresetSheetsCoreZhCN from '@univerjs/preset-sheets-core/locales/zh-CN';
import { defaultTheme } from '@univerjs/themes';
import '@univerjs/preset-sheets-core/lib/index.css';

// 与界面设计稿对齐：主色改墨黑、灰阶改暖灰、强调色改朱红，去掉 Univer 默认的蓝紫
const inkTheme = {
  ...defaultTheme,
  primary: {
    50: '#F7F6F3', 100: '#EFEDE7', 200: '#E3E0D8', 300: '#CFCABD', 400: '#A3A7AE',
    500: '#8D929C', 600: '#16181D', 700: '#16181D', 800: '#0F1014', 900: '#0A0B0E',
  },
  gray: {
    50: '#FBFAF7', 100: '#F6F5F1', 200: '#E3E0D8', 300: '#CFCABD', 400: '#A3A7AE',
    500: '#8D929C', 600: '#5A5F6A', 700: '#3A3F47', 800: '#16181D', 900: '#0F1014',
  },
  blue: {
    50: '#F7F6F3', 100: '#EFEDE7', 200: '#E3E0D8', 300: '#CFCABD', 400: '#A3A7AE',
    500: '#8D929C', 600: '#5A5F6A', 700: '#3A3F47', 800: '#16181D', 900: '#0F1014',
  },
  red: {
    50: '#FBEEEA', 100: '#F6DCD5', 200: '#E7B9B0', 300: '#D99A8E', 400: '#C53A2A',
    500: '#C53A2A', 600: '#A83021', 700: '#8E2A1D', 800: '#6E2016', 900: '#4F170F',
  },
};

export function createUniverInstance(container, snapshotUniverData) {
  const preset = UniverSheetsCorePreset({
    container,
    footer: { addSheetButtonConfig: { show: false } },
  });
  const univer = new Univer({
    theme: inkTheme,
    locale: LocaleType.ZH_CN,
    locales: { [LocaleType.ZH_CN]: UniverPresetSheetsCoreZhCN },
    logLevel: LogLevel.WARN,
  });
  if (!preset?.plugins?.length) {
    throw new Error('UniverSheetsCorePreset 契约变化: plugins 为空');
  }
  const seen = new Set();
  for (const entry of preset.plugins) {
    const [ctor, options] = Array.isArray(entry) ? entry : [entry, undefined];
    if (typeof ctor !== 'function') continue;
    if (seen.has(ctor)) continue;
    seen.add(ctor);
    univer.registerPlugin(ctor, options);
  }
  const univerAPI = FUniver.newAPI(univer);
  univerAPI.createWorkbook(snapshotUniverData);
  return { univer, univerAPI };
}

export function disposeUniver(univer) {
  try {
    if (univer && typeof univer.dispose === 'function') univer.dispose();
  } catch (e) {
    // ignore dispose noise
  }
}
