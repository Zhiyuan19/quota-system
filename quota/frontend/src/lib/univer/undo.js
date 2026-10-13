/**
 * 撤销栈封装 —— 全项目**唯一**碰 `IUndoRedoService` 的地方。
 *
 * 为什么需要它（实测，见计划 2 的 T0 结论）：
 *   1. 只读底纹是用 facade 命令画的 ⇒ 每次实例创建都往撤销栈塞 20 条装饰记录
 *      （`STACK_CAPACITY = 20`，core/lib/es/index.js:18407），撤销键因此常亮、
 *      点了只撤掉底纹 —— 用户看到的是"撤销没效果"。
 *   2. 本地行操作要多条命令合成一条撤销记录，用 `__tempBatchingUndoRedo`。
 *
 * ⚠️ 两条 API 都是 `@ignore` 的内部面（`Univer.__getInjector` 与
 * `IUndoRedoService.__tempBatchingUndoRedo`），升级 Univer 前必须回归
 * `e2e/test_local_undo.py` 与 `e2e/test_local_undo_move.py`。故这里全部
 * try/catch + 返回布尔，取不到服务时**退化为无操作**，不抛错（撤销键变灰
 * 是体验优化，不能因为拿不到内部面就让整页渲染失败）。
 */
import { IUndoRedoService } from '@univerjs/core';

const serviceOf = (univer) => {
  const injector = univer?.__getInjector?.();
  return injector?.get?.(IUndoRedoService) || null;
};

/** 当前工作簿的 unitId（撤销栈按 unitId 分栈） */
const unitIdOf = (univerAPI) => univerAPI?.getActiveWorkbook?.()?.getId?.() || null;

/**
 * 清空当前工作簿的撤销/重做栈。
 * 用途：实例创建后（首次加载 / 保存成功重建 / 放弃修改重建）画完只读底纹再调用，
 * 使静止状态下栈为空、撤销键为灰。
 * @returns {boolean} 是否真的清到了（false = 取不到服务或没有 unitId）
 */
export const clearUndoRedo = (univer, univerAPI) => {
  try {
    const unitId = unitIdOf(univerAPI);
    const svc = serviceOf(univer);
    if (!unitId || !svc?.clearUndoRedo) return false;
    svc.clearUndoRedo(unitId);
    return true;
  } catch (e) {
    console.warn('[undo] clearUndoRedo 失败（撤销栈未清）：', e);
    return false;
  }
};

/**
 * 把 `fn` 里的所有命令合成**一条**撤销记录（一次 Ctrl+Z 全部还原）。
 *
 * 用途：调序要写两行（每行一段连续列）⇒ 不批处理就是 2 条撤销记录，
 * 用户按一次 Ctrl+Z 只还原一半（实测：批处理后栈深 1、一次撤销全还原）。
 * 取不到服务时直接执行 `fn`（退化为多条撤销记录，功能仍正确）。
 */
export const withBatchedUndo = (univer, univerAPI, fn) => {
  let disposable = null;
  try {
    const unitId = unitIdOf(univerAPI);
    const svc = serviceOf(univer);
    if (unitId && svc?.__tempBatchingUndoRedo) {
      disposable = svc.__tempBatchingUndoRedo(unitId);
    }
  } catch (e) {
    console.warn('[undo] 批处理不可用，退化为逐条撤销记录：', e);
  }
  try {
    return fn();
  } finally {
    try { disposable?.dispose?.(); } catch (e) { console.warn('[undo] dispose 失败：', e); }
  }
};
