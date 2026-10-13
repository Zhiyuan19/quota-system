/**
 * 预览页的行级操作条（网格外，spec §8.1）。
 *
 * 只表达"用户想做什么"与"现在能不能做"：插 / 删 / 调序都是**本地**动作（会进撤销栈，
 * 点「保存修改」才写库），所以这里没有任何坐标计算，也不需要网络状态。
 *
 * 入参是「行号 + 该表本地行序（行号 → 行 key）」：本地插行后 `coord_map` / `editable`
 * 的行号会整体漂移，只有 `lineKeys` 与网格行号恒同构。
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

const { Text } = Typography;

const PreviewRowToolbar = ({
  sheetName, selectedRow, selectedKey, lineKeys, saving,
  supplyType, onSupplyTypeChange, onDelete, onMove, onAdd,
}) => {
  const supported = ROW_OP_SHEETS.includes(sheetName);
  const arr = lineKeys?.[sheetName] || [];
  const row0 = Number.isInteger(selectedRow) ? selectedRow - 1 : null;
  // 行身份以父组件解析出的 key 为准（与 lineKeys 同源）；拿不到时用 lineKeys 兜一次
  //（选区刚变化、两处状态差一帧时）。
  const key = selectedKey ?? (row0 === null ? null : arr[row0] || null);
  const hasRow = Boolean(key);
  const busy = saving;

  // "能不能操作"只与"选中的是不是一行数据"有关：本地先行之后，脏数据不再阻止行操作
  //（行操作本身就是可撤销的本地动作，D8 的"有未保存的修改，请先保存或放弃"已作废）。
  const canInsert = supported && !busy && hasRow;
  const canDelete = supported && !busy && hasRow;
  const canMoveUp = supported && !busy && hasRow && row0 > 0 && Boolean(arr[row0 - 1]);
  const canMoveDown = supported && !busy && hasRow && Boolean(arr[row0 + 1]);

  // 与"具体哪一行"无关的阻塞原因。
  // `!sheetName` 必须排在 `!supported` 之前：选区被清空（删除行之后的那一帧）时
  // sheetName 是 null，报"不支持行操作"是错话 —— 那只是还没读到选区而已。
  const baseReason = busy ? '正在处理，请稍候'
    : !sheetName ? '正在读取当前工作表…'
      : !supported ? '当前工作表不支持行操作（仅表三甲 / 表三丙 / 表四主材 / 表四设备 / 集成工作量细表）'
        : null;

  const reason = baseReason || (hasRow
    ? null
    : '请先选中一行数据（表头 / 合计行 / 空白行不能作为操作行）');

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
