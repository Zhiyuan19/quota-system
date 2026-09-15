/**
 * 预览页的行级操作条（网格外，spec §8.1）。
 *
 * 只表达"用户想做什么"与"现在能不能做"；写库、顺序重排、整体重建全部由服务端完成
 * （spec §12 D2），所以这里没有任何坐标计算。
 *
 * 禁用原因用**常显的次要文字**写在右侧，而不是 Tooltip：
 * 一是用户不用悬停就能看到（antd 的 disabled 按钮本来就吞掉 hover 事件），
 * 二是 E2E 要断言这段文案，常显文本最稳。
 */
import { Button, Space, Select, Typography } from 'antd';
import {
  PlusOutlined, DeleteOutlined, ArrowUpOutlined, ArrowDownOutlined,
} from '@ant-design/icons';
import {
  ROW_OP_SHEETS, ADD_LABELS, SUPPLY_TYPES, SHEETS_REQUIRING_ANCHOR,
  rowEntryOf, hasAnyRecord,
} from '../lib/preview/rowOps';

const { Text } = Typography;

const PreviewRowToolbar = ({
  sheetName, selectedRow, coordMap, dirtyCount, saving,
  supplyType, onSupplyTypeChange, onOp, onAdd,
}) => {
  const supported = ROW_OP_SHEETS.includes(sheetName);
  const entry = rowEntryOf(coordMap, sheetName, Number.isInteger(selectedRow) ? selectedRow - 1 : null);
  const anchorId = entry?.record_id ?? null;
  const hasAnchor = Number.isInteger(anchorId);

  const dirty = dirtyCount > 0;
  const busy = saving;

  // 能不能插入 / 能不能删改，判据不同（§0.5 决策 A）：
  //   删、移：必须有锚点行（record_id 是整数）
  //   插入：有锚点最好；该表**没有真记录**时也允许（无锚点 = 插到最前 / 该段段首），
  //         但表四设备例外 —— 它的新行必须继承锚点大类，无锚点必被后端 400 拒。
  const anyRecord = hasAnyRecord(coordMap, sheetName);
  const needsAnchor = SHEETS_REQUIRING_ANCHOR.includes(sheetName);
  const canInsert = supported && !busy && !dirty && (hasAnchor || (!anyRecord && !needsAnchor));

  // 与"具体哪一行/哪张表"无关的阻塞原因。
  // `!sheetName` 必须排在 `!supported` 之前：选区被清空（行操作成功后的那一帧）时
  // sheetName 是 null，报"不支持行操作"是错话 —— 那只是还没读到选区而已。
  const baseReason = busy ? '正在处理，请稍候'
    : dirty ? '有未保存的修改，请先保存或放弃'
      : !sheetName ? '正在读取当前工作表…'
        : !supported ? '当前工作表不支持行操作（仅表三甲 / 表三丙 / 表四主材 / 表四设备 / 集成工作量细表）'
          : null;

  // 选中行"不能作为操作行"时的原因，分两种：**预填显示行** vs 根本没选到数据行。
  // 预填行（record_id 为 null）在网格里看起来就是一行数据，用"请先选中一行数据"会更误导。
  const selectedReason = entry && anchorId === null
    ? '该行是预填显示行（尚未落库），不能删除或调序'
    : '请先选中一行数据（表头 / 合计行 / 空白行不能作为操作行）';

  const insertReason = baseReason || (canInsert
    ? null
    : needsAnchor && !hasAnchor
      // 表四设备：表里有没有设备，文案不同（"有一行"vs"选中一行"）
      ? (anyRecord
        ? '表四设备需要先选中一行已有设备（新行继承它的大类）'
        : '表四设备需要先有一行已有设备（新行继承它的大类）')
      : selectedReason);

  const rowOpReason = baseReason || (hasAnchor ? null : selectedReason);

  // 不变量（已穷举 4536 态验证）：Boolean(insertReason) === !canInsert；Boolean(rowOpReason) === 删/移的 disabled。
  // ⚠️ 只有一个原因槽，所以判决规则是：
  //   - 插入被挡 ⇒ 显示插入的原因
  //   - 插入可用但删/移被挡 ⇒ **也必须显示删/移的原因**
  // 漏掉后半句就会出现"三个按钮灰着却没有任何解释"（spec §8.1 要求禁用必须说明原因）。
  const reason = insertReason || rowOpReason;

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
        disabled={Boolean(rowOpReason)}
        onClick={() => onOp({ op: 'delete', record_id: anchorId })}
      >
        删除行
      </Button>
      <Button
        size="small"
        icon={<ArrowUpOutlined />}
        disabled={Boolean(rowOpReason)}
        onClick={() => onOp({ op: 'move', record_id: anchorId, direction: 'up' })}
      >
        上移
      </Button>
      <Button
        size="small"
        icon={<ArrowDownOutlined />}
        disabled={Boolean(rowOpReason)}
        onClick={() => onOp({ op: 'move', record_id: anchorId, direction: 'down' })}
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
