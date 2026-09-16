/**
 * 定额检索对话框 —— 表三甲 / 表三丙的「添加定额」（spec §8.1 / G2）。
 *
 * 用编辑器**同一个接口、同一套字段名**（EditableBudgetTable.jsx:45-64 是既有调用点，
 * 字段 shape 见 backend/app/api/budget_entries.py:178-184）：
 *   GET /agent/budget-entries/quota-search?q=&budget_type=&limit=
 *   → [{quota_no, quota_name, unit, skilled_days, unskilled_days, machines: [...]}]
 *
 * 本组件**不发插入请求、不碰 Univer**：它只负责"选中哪条定额"，由父组件提交。
 * 单位 / 工日由服务端按 quota_no 从参照库带出（spec §12 D4），前端不参与。
 */
import { useState } from 'react';
import { Modal, Input, Table, Typography, message } from 'antd';
import api from '../api';

const { Text } = Typography;

const QuotaPickerModal = ({ open, budgetType, submitting, onCancel, onPick }) => {
  const [keyword, setKeyword] = useState('');
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(false);
  const [picked, setPicked] = useState(null);

  const search = async (value) => {
    const q = (value || '').trim();
    if (!q) {
      message.info('请输入关键词（项目名称或定额编号）');
      return;
    }
    setLoading(true);
    try {
      const res = await api.get('/agent/budget-entries/quota-search', {
        params: { q, budget_type: budgetType, limit: 30 },
      });
      const hits = (res.data || []).map((h) => ({
        quota_no: h.quota_no,
        quota_name: h.quota_name,
        unit: h.unit || '',
        skilled_days: h.skilled_days || 0,
        unskilled_days: h.unskilled_days || 0,
        machines: h.machines || [],
      }));
      // 表三丙沿用编辑器的口径：只列"至少有一个台班>0 的仪表"的定额
      // （EditableBudgetTable.jsx:161-164）。不沿用的话用户可能选到没有仪表费的定额，
      // 插进去那行的台班合计/合价注定是 0 —— 而仪表明细本就留空由用户手填。
      const usable = budgetType === 'instrument'
        ? hits.filter((h) => (h.machines || []).some((m) => (m.machine_qty_per_unit || 0) > 0))
        : hits;
      setRows(usable);
      setPicked(null);
      if (!usable.length) message.info('没有匹配的定额');
    } catch (e) {
      message.error(e?.response?.data?.detail || e.message || '搜索定额失败');
    } finally {
      setLoading(false);
    }
  };

  const close = () => {
    setKeyword('');
    setRows([]);
    setPicked(null);
    onCancel();
  };

  const columns = [
    { title: '定额编号', dataIndex: 'quota_no', width: 120 },
    { title: '项目名称', dataIndex: 'quota_name' },
    { title: '单位', dataIndex: 'unit', width: 70 },
    { title: '技工(工日)', dataIndex: 'skilled_days', width: 95, align: 'right' },
    { title: '普工(工日)', dataIndex: 'unskilled_days', width: 95, align: 'right' },
  ];

  return (
    <Modal
      open={open}
      title={budgetType === 'instrument' ? '添加表三丙定额' : '添加表三甲定额'}
      width={760}
      okText="插入到选中行之后"
      cancelText="取消"
      okButtonProps={{ disabled: !picked, loading: submitting }}
      onOk={() => onPick({ quota_no: picked.quota_no })}
      onCancel={close}
      destroyOnHidden
    >
      <Input.Search
        placeholder="输入项目名称或定额编号，如 母线 / TSY3-031"
        enterButton="搜索"
        value={keyword}
        onChange={(e) => setKeyword(e.target.value)}
        onSearch={search}
        loading={loading}
        style={{ marginBottom: 12 }}
      />
      <Table
        rowKey="quota_no"
        size="small"
        loading={loading}
        dataSource={rows}
        columns={columns}
        pagination={false}
        scroll={{ y: 320 }}
        rowSelection={{
          type: 'radio',
          selectedRowKeys: picked ? [picked.quota_no] : [],
          onChange: (_keys, selectedRows) => setPicked(selectedRows[0] || null),
        }}
        onRow={(record) => ({ onClick: () => setPicked(record), style: { cursor: 'pointer' } })}
      />
      <Text type="secondary" style={{ fontSize: 12 }}>
        选中即由服务端带出单位与工日；插入位置＝打开对话框时选中的那一行的下方。
      </Text>
    </Modal>
  );
};

export default QuotaPickerModal;
