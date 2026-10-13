/**
 * 预览页的行级操作条（网格外，spec §8.1）。
 *
 * 只表达"用户想做什么"与"现在能不能做"：插 / 删 / 调序都是**本地**动作（会进撤销栈，
 * 点「保存修改」才写库），所以这里没有任何网络状态。
 *
 * 入参是「行号 + 该表本地行序（行号 → 行 key）」：本地插行后 `coord_map` / `editable`
 * 的行号会整体漂移，只有 `lineKeys` 与网格行号恒同构。
 *
 * 两条跨行判据要**现读网格取值**（表四主材的供货类型在 J 列、表四设备的分类编号在 A 列），
 * 故用 `setup.js` 的 `getUniverApi()` 取 facade —— 🔴 **两条路都不能走**：
 * 读 `window.__univerAPI` 只在 DEV 存在（生产会让表四设备的按钮恒灰）；
 * 经 React ref 传下来会在渲染期访问 `.current`（`react-hooks/refs` 判错，且首屏是 undefined）。
 *
 * 禁用原因用**常显的次要文字**写在右侧，而不是 Tooltip：
 * 一是用户不用悬停就能看到（antd 的 disabled 按钮本来就吞掉 hover 事件），
 * 二是 E2E 要断言这段文案，常显文本最稳。
 */
import { Button, Space, Select, Typography } from 'antd';
import {
  PlusOutlined, DeleteOutlined, ArrowUpOutlined, ArrowDownOutlined,
} from '@ant-design/icons';
import { ROW_OP_SHEETS, ADD_LABELS, SUPPLY_TYPES } from '../lib/preview/rowOps';
import { supplySegment, categoryOf } from '../lib/preview/localRows';
import { getUniverApi } from '../lib/univer/setup';

const { Text } = Typography;

/** 表四主材的供货类型列（J，0 基 9）；表四设备的分类编号列（A，0 基 0） */
const SUPPLY_COL0 = 9;
const CATEGORY_COL0 = 0;

const PreviewRowToolbar = ({
  sheetName, selectedRow, selectedKey, lineKeys,
  supplyType, onSupplyTypeChange, onDelete, onMove, onAdd, saving,
}) => {
  const supported = ROW_OP_SHEETS.includes(sheetName);
  const arr = lineKeys?.[sheetName] || [];
  const row0 = Number.isInteger(selectedRow) ? selectedRow - 1 : null;
  // 行身份以父组件解析出的 key 为准（与 lineKeys 同源）；拿不到时用 lineKeys 兜一次
  //（选区刚变化、两处状态差一帧时）。
  const key = selectedKey ?? (row0 === null ? null : arr[row0] || null);
  const hasRow = Boolean(key);
  const busy = saving;

  /** 读某（0 基）行某（0 基）列的显示值；表 / 行取不到时返回空串。 */
  const cellAt = (r, col0) => {
    const ws = getUniverApi()?.getActiveWorkbook?.()?.getSheetByName?.(sheetName);
    if (!ws || r === null || r < 0) return '';
    return String(ws.getRange(r, col0, 1, 1).getValue() ?? '');
  };

  // 表四主材：选中行所在段 ≠ 所选供货类型 ⇒ 不许插。
  // 否则本地插在这、保存时被服务端按段重排到段尾 ⇒ 用户看到"行自己跳走了"。
  // 取不到供货类型时按甲供（段 0）算 —— 与服务端 `preview_commit` 的归一一致。
  const crossSegment = sheetName === '表四主材' && hasRow
    && supplySegment(cellAt(row0, SUPPLY_COL0) || '甲供材料') !== supplySegment(supplyType);

  // 表四设备：与相邻行的大类（A 列首段，如 `2.3.5` → `2`）不同 ⇒ 该方向不许互换。
  // 保存时服务端按大类分块重排，跨大类互换等于隐性 no-op（用户看到"移了又被排回去"）。
  const categoryMismatchAt = (otherRow) => {
    if (sheetName !== '表四设备' || !hasRow || !arr[otherRow]) return false;
    const here = categoryOf(cellAt(row0, CATEGORY_COL0));
    const there = categoryOf(cellAt(otherRow, CATEGORY_COL0));
    return Boolean(here) && Boolean(there) && here !== there;
  };
  const upBlockedByCategory = categoryMismatchAt(row0 - 1);
  const downBlockedByCategory = categoryMismatchAt(row0 + 1);

  // 表四主材：与相邻行的供货段（J 列，见 supplySegment）不同 ⇒ 该方向不许互换。
  // 与上面的"跨段插入"同源判据：保存时服务端按供货段分段重排，跨段互换同样是隐性 no-op。
  // 取不到供货类型的行按甲供（段 0）算 —— 与 crossSegment / 服务端 `preview_commit` 一致。
  const segmentMismatchAt = (otherRow) => {
    if (sheetName !== '表四主材' || !hasRow || !arr[otherRow]) return false;
    const here = supplySegment(cellAt(row0, SUPPLY_COL0) || '甲供材料');
    const there = supplySegment(cellAt(otherRow, SUPPLY_COL0) || '甲供材料');
    return here !== there;
  };
  const upBlockedBySegment = segmentMismatchAt(row0 - 1);
  const downBlockedBySegment = segmentMismatchAt(row0 + 1);

  // "能不能操作"只与"选中的是不是一行数据 + 跨段 / 跨大类判据"有关：本地先行之后，
  // 脏数据不再阻止行操作（行操作本身就是可撤销的本地动作，D8 的"有未保存的修改，
  // 请先保存或放弃"已作废）。
  const canInsert = supported && !busy && hasRow && !crossSegment;
  const canDelete = supported && !busy && hasRow;
  const canMoveUp = supported && !busy && hasRow && row0 > 0 && Boolean(arr[row0 - 1])
    && !upBlockedByCategory && !upBlockedBySegment;
  const canMoveDown = supported && !busy && hasRow && Boolean(arr[row0 + 1])
    && !downBlockedByCategory && !downBlockedBySegment;

  // 与"具体哪一行"无关的阻塞原因。
  // `!sheetName` 必须排在 `!supported` 之前：选区被清空（删除行之后的那一帧）时
  // sheetName 是 null，报"不支持行操作"是错话 —— 那只是还没读到选区而已。
  const baseReason = busy ? '正在处理，请稍候'
    : !sheetName ? '正在读取当前工作表…'
      : !supported ? '当前工作表不支持行操作（仅表三甲 / 表三丙 / 表四主材 / 表四设备 / 集成工作量细表）'
        : null;

  const reason = baseReason
    || (!hasRow ? '请先选中一行数据（表头 / 合计行 / 空白行不能作为操作行）' : null)
    || (crossSegment ? '请先选中同供货类型的行' : null)
    || (upBlockedBySegment || downBlockedBySegment ? '跨供货段的行不能互换顺序' : null)
    || (upBlockedByCategory || downBlockedByCategory ? '跨设备大类的行不能互换顺序' : null);

  return (
    <Space size={8} wrap>
      <Button
        size="small"
        type="primary"
        icon={<PlusOutlined />}
        disabled={!canInsert}
        onClick={onAdd}
      >
        {ADD_LABELS[sheetName] || '插入行'}
      </Button>
      <Button
        size="small"
        icon={<DeleteOutlined />}
        danger
        disabled={!canDelete}
        onClick={() => onDelete()}
      >
        删除行
      </Button>
      <Button
        size="small"
        icon={<ArrowUpOutlined />}
        disabled={!canMoveUp}
        onClick={() => onMove('up')}
      >
        上移
      </Button>
      <Button
        size="small"
        icon={<ArrowDownOutlined />}
        disabled={!canMoveDown}
        onClick={() => onMove('down')}
      >
        下移
      </Button>
      {sheetName === '表四主材' && (
        <Space size={4}>
          <Text type="secondary" style={{ fontSize: 12 }}>供货类型</Text>
          <Select
            size="small"
            style={{ width: 110 }}
            value={supplyType}
            disabled={busy}
            options={SUPPLY_TYPES.map((s) => ({ value: s, label: s }))}
            onChange={onSupplyTypeChange}
          />
        </Space>
      )}
      <Text data-testid="row-op-reason" type="warning" style={{ fontSize: 12 }}>
        {reason || ''}
      </Text>
    </Space>
  );
};

export default PreviewRowToolbar;
