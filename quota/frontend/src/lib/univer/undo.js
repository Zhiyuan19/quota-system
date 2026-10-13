/**
 * 撤销栈封装 —— 全项目**唯一**碰 `IUndoRedoService` 的地方。
 *
 * 为什么需要它（实测，见计划 2 的 T0 结论）：
 *   1. 只读底纹是用 facade 命令画的 ⇒ 每次实例创建都往撤销栈塞 20 条装饰记录
 *      （`STACK_CAPACITY = 20`，core/lib/es/index.js:18407），撤销键因此常亮、
 *      点了只撤掉底纹 —— 用户看到的是"撤销没效果"。
 *   2. 本地行操作要多条命令合成一条撤销记录：调序用 `__tempBatchingUndoRedo`
 *      （`withBatchedUndo`），插行用 `withSingleUndoStep`（批处理的追加顺序在这里是错的，
 *      理由见它的 docstring）。
 *
 * ⚠️ 碰的内部面共三个：`Univer.__getInjector`（@ignore）、
 * `IUndoRedoService.__tempBatchingUndoRedo`（@ignore）与
 * `IUndoRedoService._undoStacks`（私有字段，连 @ignore 都没有）。升级 Univer 前必须回归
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

/** 当前工作簿的撤销栈数组（**私有字段** `_undoStacks`；取不到返回 null） */
const undoStackOf = (univer, univerAPI) => {
  try {
    const unitId = unitIdOf(univerAPI);
    const stack = unitId ? serviceOf(univer)?._undoStacks?.get?.(unitId) : null;
    return Array.isArray(stack) ? stack : null;
  } catch (e) {
    console.warn('[undo] 取撤销栈失败（不合并撤销记录）：', e);
    return null;
  }
};

/**
 * 把 `before` 之后新增的撤销记录收敛成一条：**留第一条的 undoMutations**，
 * 把其余条目的 redoMutations 挂到第一条上，然后丢掉其余条目。
 *
 * 每一步都先算后改，任一步抛错都只是"没合并成"（记录仍在栈上），不会丢记录。
 */
const mergeNewEntriesIntoFirst = (stack, before) => {
  try {
    if (stack.length <= before + 1) return;   // 没新增 / 只有一条：无需合并
    const first = stack[before];
    if (!first || !Array.isArray(first.redoMutations)) return;
    for (let i = before + 1; i < stack.length; i += 1) {
      const item = stack[i];
      if (Array.isArray(item?.redoMutations)) first.redoMutations.push(...item.redoMutations);
    }
    stack.splice(before + 1, stack.length - before - 1);
  } catch (e) {
    console.warn('[undo] 合并撤销记录失败（退化为多条，功能仍正确）：', e);
  }
};

/**
 * 把 `fn` 里新增的多条撤销记录收敛成**一条**：只保留**第一步**的撤销动作，
 * 把其余步骤的重做动作挂到第一条上。
 *
 * 用途：本地插行 = 「插空行」+「往新行写带出值」两条命令，二者在语义上是**一次**原子
 * 插入 —— 撤销 = 删掉这一行（写在它上面的值随行一起消失），重做 = 重新插行并写回值。
 *
 * ⚠️ **不能**用 `withBatchedUndo` 代替：批处理把后一条的 `undoMutations` **追加**到第一条
 * 之后（`LocalUndoRedoService._tryBatchingElements`），而撤销是 `sequenceExecute` 按数组
 * 顺序逐条执行 ⇒ 会「先删掉新行、再把'写值前的空格子'写回**已经上移一格**的那一行」，
 * 抹掉锚点下一行的内容（`sheet.command.set-range-values` 的 undo 载荷是写之前的旧值快照，
 * 空格子的旧值是 null ⇒ 目标格被 `realDeleteValue`）。
 * 实测（反证）：把本函数退化成直通（= 拆成两条撤销记录）后，
 * `test_reported_bug_insert_then_undo_removes_row` 立刻 FAILED —— 一次撤销只把新行的值清空、
 * 行本身还在，正是用户报障的"点了撤销行不消失"。
 *
 * ⚠️ 能这么合并的前提是"后续步骤只改第一步创建出来的东西"（这里正成立）。别拿它去合并
 * 两个互相独立的操作。
 *
 * ⚠️ 取不到内部面时原样退化：多条撤销记录，用户要按两次 Ctrl+Z，**功能仍正确**。
 * 已知边界：栈满（`STACK_CAPACITY = 20`）时新记录会把最老的挤掉、栈长不再增长，
 * 此时识别不出"本次新增"，于是不合并 —— 同样只是多按一次 Ctrl+Z，不会丢数据。
 */
export const withSingleUndoStep = (univer, univerAPI, fn) => {
  const stack = undoStackOf(univer, univerAPI);
  const before = stack ? stack.length : 0;
  try {
    return fn();
  } finally {
    if (stack) mergeNewEntriesIntoFirst(stack, before);
  }
};
