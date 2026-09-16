/**
 * 集成内容选择对话框 —— 集成工作量细表的「添加集成内容」。
 *
 * 选项来自 `GET /agent/integration-workload/options`（与编辑器**同一份数据源**，
 * 见 EditableIntegrationWorkloadTable.jsx:112-117）：按 category 分组的 work_items
 * 加上一份全局 attrs。
 *
 * ⚠️ 本组件**不预解析单位工日**：解析由服务端在 insert 时用它自己的 resolve 实现完成
 * （spec §12 D4 的直接后果 —— "属性系数"语义只应有一处定义，前端再写一套必然漂移）。
 * 解析不出或**多命中需要消歧**时，后端返回 400 `workload_unresolved` 且透传成因，
 * 由 parseRowOpError 映射成可读文案。
 */
import { useEffect, useState } from 'react';
import { Modal, Select, Typography, message } from 'antd';
import { getWorkloadOptions } from '../lib/api/integrationWorkload';

const { Text } = Typography;

const WorkItemPickerModal = ({ open, submitting, onCancel, onPick }) => {
  const [options, setOptions] = useState({ categories: [], attrs: [] });
  const [workItem, setWorkItem] = useState(null);
  const [attr, setAttr] = useState(null);

  useEffect(() => {
    if (!open) return;
    getWorkloadOptions()
      .then((opts) => setOptions({ categories: opts.categories || [], attrs: opts.attrs || [] }))
      .catch((e) => message.error(e?.response?.data?.detail || e.message || '加载集成内容选项失败'));
  }, [open]);

  /**
   * 关闭时清掉自身 state。必须挂在 `open` 信号上（而不是指望 close / 卸载）：
   * destroyOnHidden 清不掉组件自身 state，而成功路径直接 setPickerOpen(false)、
   * 不经过 onCancel —— 复用 Task 5 的教训，这里两条路都覆盖。
   */
  useEffect(() => {
    if (!open) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setWorkItem(null);
    setAttr(null);
  }, [open]);

  const workItemOptions = (options.categories || []).map((c) => ({
    label: c.category,
    options: (c.work_items || []).map((w) => ({ value: w, label: w })),
  }));
  const attrOptions = (options.attrs || []).map((a) => ({ value: a, label: a }));

  const close = () => onCancel();

  return (
    <Modal
      open={open}
      title="添加集成内容"
      width={560}
      okText="插入到选中行之后"
      cancelText="取消"
      okButtonProps={{ disabled: !workItem, loading: submitting }}
      onOk={() => {
        if (!workItem) return;
        onPick({ work_item: workItem, attr: attr || '' });
      }}
      onCancel={close}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div>
          <Text type="secondary" style={{ fontSize: 12 }}>集成内容</Text>
          <Select
            showSearch
            style={{ width: '100%' }}
            placeholder="请选择或搜索（如 交换机）"
            value={workItem || undefined}
            options={workItemOptions}
            optionFilterProp="label"
            onChange={setWorkItem}
          />
        </div>
        <div>
          <Text type="secondary" style={{ fontSize: 12 }}>属性</Text>
          <Select
            style={{ width: '100%' }}
            placeholder="请选择（新增 / 利旧搬迁 / 扩容 / 现网调测）"
            value={attr || undefined}
            options={attrOptions}
            allowClear
            onChange={setAttr}
          />
        </div>
        <Text type="secondary" style={{ fontSize: 12 }}>
          单位与单位定额值由服务端解析带出；若同名集成内容命中多行，服务端会拒绝并要求消歧，不会替你猜。
        </Text>
      </div>
    </Modal>
  );
};

export default WorkItemPickerModal;
