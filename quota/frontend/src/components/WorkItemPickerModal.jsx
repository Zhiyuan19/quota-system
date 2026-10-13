/**
 * 集成内容选择对话框 —— 集成工作量细表的「添加集成内容」。
 *
 * 选项来自 `GET /agent/integration-workload/options`（与编辑器**同一份数据源**，
 * 见 EditableIntegrationWorkloadTable.jsx:112-117）：按 category 分组的 work_items
 * 加上一份全局 attrs。
 *
 * ⚠️ "属性系数"的语义仍只有**服务端一处**定义：这里在点确定时**调服务端**解析
 * （`GET /agent/integration-workload/resolve`，与保存时同一个 `resolve_workload_entry`），
 * 前端不自己算。解析不出或**多命中需要消歧**时 `ok=false` + `message` ⇒ 就地提示、
 * **不插入**（与旧行为一致：旧路径同样会 400）。
 * 解析出的单位 / 单位工日随 onPick 交给父组件，用于**插行后当场显示**；
 * 保存时服务端仍会重新解析（前端那份被 `localRows.DISPLAY_ONLY_COLS` 挡在载荷之外）。
 */
import { useEffect, useState } from 'react';
import { Modal, Select, Typography, message } from 'antd';
import { getWorkloadOptions, resolveWorkloadDays } from '../lib/api/integrationWorkload';

const { Text } = Typography;

const WorkItemPickerModal = ({ open, submitting, onCancel, onPick }) => {
  const [options, setOptions] = useState({ categories: [], attrs: [] });
  const [workItem, setWorkItem] = useState(null);
  const [attr, setAttr] = useState(null);
  /** 点确定后正在向服务端解析单位工日（解析不出就不插行） */
  const [resolving, setResolving] = useState(false);

  /** 解析单位工日并交给父组件插入；解析失败就地提示，不插行 */
  const submit = async () => {
    if (!workItem || resolving) return;
    setResolving(true);
    try {
      const res = await resolveWorkloadDays(workItem, attr || '');
      if (!res?.ok) {
        message.error(res?.message
          || `解析不出「${workItem}」的单位工日，请换个属性或先补参照库`);
        return;
      }
      onPick({
        work_item: workItem,
        attr: attr || '',
        unit: res.unit || '',
        unit_days: res.unit_days ?? 0,
      });
    } catch (e) {
      message.error(e?.response?.data?.detail || e.message || '解析单位工日失败');
    } finally {
      setResolving(false);
    }
  };

  useEffect(() => {
    if (!open) return;
    getWorkloadOptions()
      .then((opts) => setOptions({ categories: opts.categories || [], attrs: opts.attrs || [] }))
      .catch((e) => message.error(e?.response?.data?.detail || e.message || '加载集成内容选项失败'));
  }, [open]);

  /**
   * 关闭时清掉自身 state（与 QuotaPickerModal 同一方向）。必须挂在 `open` 信号上
   * （而不是指望 close / 卸载）：destroyOnHidden 清不掉组件自身 state，而成功路径
   * 直接 setPickerOpen(false)、不经过 onCancel —— 复用 Task 5 的教训，两条路都覆盖。
   */
  useEffect(() => {
    if (!open) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setWorkItem(null);
      setAttr(null);
    }
  }, [open]);

  const workItemOptions = (options.categories || []).map((c) => ({
    label: c.category,
    options: (c.work_items || []).map((w) => ({ value: w, label: w })),
  }));
  const attrOptions = (options.attrs || []).map((a) => ({ value: a, label: a }));

  return (
    <Modal
      open={open}
      title="添加集成内容"
      width={560}
      okText="插入到选中行之后"
      cancelText="取消"
      okButtonProps={{ disabled: !workItem, loading: submitting || resolving }}
      onOk={submit}
      onCancel={onCancel}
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
          点「插入」时向服务端解析单位与单位定额值（保存时会再复核一遍）；
          若同名集成内容命中多行，服务端会拒绝并要求消歧，不会替你猜。
        </Text>
      </div>
    </Modal>
  );
};

export default WorkItemPickerModal;
