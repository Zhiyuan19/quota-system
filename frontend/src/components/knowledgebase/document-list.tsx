"use client";

import { useState, useMemo, useCallback } from "react";
import { Table, Input, Select, Button, Switch, Dropdown, message } from "antd";
import type { TableColumnsType } from "antd";
import { Search, Plus, MoreHorizontal } from "lucide-react";
import { Button as ShadcnButton } from "@/components/ui/button";
import { useDifyDocuments } from "@/hooks/use-dify-documents";
import { useDifyDatasets } from "@/hooks/use-dify-datasets";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { difyApi } from "@/lib/api/dify";
import type { DifyDocument } from "@/types/dify";
import { FilePickerModal } from "./file-picker-modal";
import {
  upload_files_to_dify,
} from "@/lib/api/consult";
import { toast } from "sonner";

export interface DocumentItem {
  id: string;
  name: string;
  segmentMode: string;
  charCount: number;
  recallCount: number;
  uploadTime: string;
  uploadTimestamp: number; // 用于排序的原始时间戳
  status: "available" | "queuing" | "indexing" | "error";
  enabled: boolean;
  archived: boolean;
}

interface DocumentListProps {
  datasetId: string;
}

function formatTimestamp(ts: number | undefined): string {
  if (!ts) return "";
  const ms = ts > 10_000_000_000 ? ts : ts * 1000;
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function DocumentList({ datasetId }: DocumentListProps) {
  const [searchKeyword, setSearchKeyword] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [sortBy, setSortBy] = useState("uploadTime");
  const [currentPage, setCurrentPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const queryClient = useQueryClient();

  // 获取文档列表
  const { data: documentsData, isLoading: documentsLoading } = useDifyDocuments(
    datasetId,
    {
      page: currentPage,
      limit: pageSize,
    }
  );

  // 更新文档状态的 mutation
  const updateStatusMutation = useMutation({
    mutationFn: ({
      action,
      documentIds,
    }: {
      action: string;
      documentIds: string[];
    }) => difyApi.updateDocumentsStatus(datasetId, action, documentIds),
    onSuccess: () => {
      message.success("操作成功");
      queryClient.invalidateQueries({
        queryKey: ["dify", "documents", datasetId],
      });
    },
    onError: (error: Error) => {
      message.error(`操作失败：${error.message}`);
    },
  });

  // 删除文档的 mutation
  const deleteDocumentMutation = useMutation({
    mutationFn: (documentId: string) =>
      difyApi.deleteDocument(datasetId, documentId),
    onSuccess: () => {
      message.success("删除成功");
      queryClient.invalidateQueries({
        queryKey: ["dify", "documents", datasetId],
      });
      // 如果当前页没有数据了，回到上一页
      if (documents.length === 1 && currentPage > 1) {
        setCurrentPage(currentPage - 1);
      }
    },
    onError: (error: Error) => {
      message.error(`删除失败：${error.message}`);
    },
  });

  // 获取知识库信息（用于获取 document_count）
  const { data: datasetsData } = useDifyDatasets({}, 20);
  const dataset = useMemo(() => {
    if (!datasetsData) return null;
    const datasets = datasetsData.pages.flatMap((p) => p.items ?? []);
    return datasets.find((ds) => ds.id === datasetId);
  }, [datasetsData, datasetId]);

  // 转换数据格式
  const allDocuments: DocumentItem[] = useMemo(() => {
    if (!documentsData?.data) return [];
    return documentsData.data.map((doc: DifyDocument) => ({
      id: doc.id,
      name: doc.name,
      segmentMode: "父子", // 默认值
      charCount: doc.word_count ?? 0,
      recallCount: doc.hit_count ?? 0,
      uploadTime: formatTimestamp(doc.created_at),
      uploadTimestamp: doc.created_at, // 保存原始时间戳用于排序
      status: doc.display_status,
      enabled: doc.enabled,
      archived: doc.archived,
    }));
  }, [documentsData]);

  // 根据搜索关键词和状态过滤和排序文档
  const documents: DocumentItem[] = useMemo(() => {
    let filtered = allDocuments;

    // 状态过滤
    if (statusFilter !== "all") {
      filtered = filtered.filter((doc) => {
        switch (statusFilter) {
          case "queuing":
            return doc.status === "queuing";
          case "indexing":
            return doc.status === "indexing";
          case "paused":
            // 已暂停：enabled 为 false 且状态不是 error
            return !doc.enabled && doc.status !== "error";
          case "error":
            return doc.status === "error";
          case "available":
            return doc.status === "available";
          case "enabled":
            return doc.enabled;
          case "disabled":
            return !doc.enabled;
          case "archived":
            return doc.archived;
          default:
            return true;
        }
      });
    }

    // 搜索过滤
    if (searchKeyword.trim()) {
      const keyword = searchKeyword.trim().toLowerCase();
      filtered = filtered.filter((doc) =>
        doc.name.toLowerCase().includes(keyword)
      );
    }

    // 排序
    const sorted = [...filtered].sort((a, b) => {
      switch (sortBy) {
        case "uploadTime":
          // 按上传时间降序（最新的在前）
          return b.uploadTimestamp - a.uploadTimestamp;
        case "charCount":
          // 按字符数降序
          return b.charCount - a.charCount;
        case "recallCount":
          // 按召回次数降序
          return b.recallCount - a.recallCount;
        default:
          return 0;
      }
    });

    return sorted;
  }, [allDocuments, searchKeyword, statusFilter, sortBy]);

  // 使用知识库的 document_count 作为总数，如果没有则使用接口返回的 total
  const totalCount = dataset?.document_count ?? documentsData?.total ?? 0;

  const formatCharCount = (count: number | null | undefined): string => {
    if (count == null || count === 0) return "0";
    if (count < 1000) return String(count);
    return `${(count / 1000).toFixed(1)}k`;
  };

  const getStatusText = (
    status: DocumentItem["status"],
    enabled: boolean,
    archived: boolean
  ): string => {
    if (archived) return "已归档";
    if (!enabled) return "已禁用";

    // enabled === true 时，根据 status 显示对应状态
    switch (status) {
      case "available":
        return "已启用";
      case "queuing":
        return "排队中";
      case "indexing":
        return "索引中";
      case "error":
        return "错误";
      default:
        return "已启用";
    }
  };

  const getStatusColor = (
    status: DocumentItem["status"],
    enabled: boolean,
    archived: boolean
  ): string => {
    if (archived) return "text-gray-600";
    if (!enabled) return "text-gray-500";

    switch (status) {
      case "available":
        return "text-green-600";
      case "queuing":
        return "text-orange-600";
      case "indexing":
        return "text-blue-600";
      case "error":
        return "text-red-600";
      default:
        return "text-gray-600";
    }
  };

  const getStatusDotColor = (
    status: DocumentItem["status"],
    enabled: boolean,
    archived: boolean
  ): string => {
    if (archived) return "bg-gray-500";
    if (!enabled) return "bg-gray-400";

    switch (status) {
      case "available":
        return "bg-green-500";
      case "queuing":
        return "bg-orange-500";
      case "indexing":
        return "bg-blue-500";
      case "error":
        return "bg-red-500";
      default:
        return "bg-gray-500";
    }
  };

  const columns: TableColumnsType<DocumentItem> = [
    {
      title: "名称",
      dataIndex: "name",
      key: "name",
      sorter: true,
      render: (text: string) => (
        <span className="truncate max-w-xs inline-block" title={text}>
          {text}
        </span>
      ),
    },
    {
      title: "分段模式",
      dataIndex: "segmentMode",
      key: "segmentMode",
    },
    {
      title: "字符数",
      dataIndex: "charCount",
      key: "charCount",
      sorter: true,
      render: (count: number) => formatCharCount(count),
    },
    {
      title: "召回次数",
      dataIndex: "recallCount",
      key: "recallCount",
      sorter: true,
    },
    {
      title: "上传时间",
      dataIndex: "uploadTime",
      key: "uploadTime",
      sorter: true,
    },
    {
      title: "状态",
      dataIndex: "status",
      key: "status",
      render: (
        status: DocumentItem["status"],
        record: DocumentItem
      ) => (
        <div className="flex items-center gap-1.5">
          <span
            className={`h-2 w-2 rounded-full ${getStatusDotColor(
              status,
              record.enabled,
              record.archived
            )}`}
          />
          <span
            className={getStatusColor(status, record.enabled, record.archived)}
          >
            {getStatusText(status, record.enabled, record.archived)}
          </span>
        </div>
      ),
    },
    {
      title: "操作",
      key: "action",
      render: (_: unknown, record: DocumentItem) => {
        // 默认打开，除非 status 为 disabled（即 enabled 为 false）
        const isChecked = record.enabled;

        const handleSwitchChange = (checked: boolean) => {
          if (checked) {
            // 打开时调用 enable 接口
            updateStatusMutation.mutate({
              action: "enable",
              documentIds: [record.id],
            });
          } else {
            // 关闭时调用 disable 接口
            updateStatusMutation.mutate({
              action: "disable",
              documentIds: [record.id],
            });
          }
        };

        return (
          <div className="flex items-center gap-2">
            <Switch
              checked={isChecked}
              size="small"
              onChange={handleSwitchChange}
              disabled={updateStatusMutation.isPending}
            />
            <Dropdown
              menu={{
                items: [
                  {
                    key: "delete",
                    label: "删除",
                    danger: true,
                    disabled: true,
                  },
                  {
                    key: record.archived ? "unarchive" : "archive",
                    label: record.archived ? "撤销归档" : "归档",
                    disabled: true,
                  },
                ],
                onClick: ({ key }) => {
                  if (key === "delete") {
                    deleteDocumentMutation.mutate(record.id);
                  } else if (key === "archive") {
                    updateStatusMutation.mutate({
                      action: "archive",
                      documentIds: [record.id],
                    });
                  } else if (key === "unarchive") {
                    updateStatusMutation.mutate({
                      action: "un_archive",
                      documentIds: [record.id],
                    });
                  }
                },
              }}
              trigger={["click"]}
            >
              <Button
                type="text"
                icon={<MoreHorizontal className="h-4 w-4" />}
                size="small"
              />
            </Dropdown>
          </div>
        );
      },
    },
  ];

  const handleUploadSubmit = useCallback(async (fileIds: number[]) => {
    const res = await upload_files_to_dify(datasetId, fileIds);
    if (res) {
      toast.success(`已上传 ${fileIds.length} 个文件`);
      queryClient.invalidateQueries({ queryKey: ["dify", "documents", datasetId] });
    } else {
      toast.error("上传失败");
      throw new Error("上传失败");
    }
  }, [datasetId, queryClient]);

  return (
    <div className="flex flex-col gap-4 px-6 pb-6">
      {/* 搜索和筛选栏 */}
      <div className="flex items-center gap-3">
        <Select
          value={statusFilter}
          onChange={setStatusFilter}
          style={{ width: 120 }}
          options={[
            { label: "全部", value: "all" },
            { label: "排队中", value: "queuing" },
            { label: "索引中", value: "indexing" },
            { label: "已暂停", value: "paused" },
            { label: "错误", value: "error" },
            { label: "可用", value: "available" },
            { label: "已启用", value: "enabled" },
            { label: "已禁用", value: "disabled" },
            { label: "已归档", value: "archived" },
          ]}
        />
        <Input
          placeholder="搜索"
          prefix={<Search className="h-4 w-4 text-muted-foreground" />}
          value={searchKeyword}
          onChange={(e) => setSearchKeyword(e.target.value)}
          className="flex-1 max-w-xs"
        />
        <Select
          value={sortBy}
          onChange={setSortBy}
          style={{ width: 150 }}
          options={[
            { label: "排序: 上传时间", value: "uploadTime" },
            { label: "排序: 字符数", value: "charCount" },
            { label: "排序: 召回次数", value: "recallCount" },
          ]}
        />
        <div className="flex-1" />
        <ShadcnButton onClick={() => setUploadModalOpen(true)} className="gap-2">
          <Plus className="h-4 w-4" />
          添加文件
        </ShadcnButton>
      </div>

      {/* 表格 */}
      <Table
        columns={columns}
        dataSource={documents}
        rowKey="id"
        loading={documentsLoading}
        pagination={{
          current: currentPage,
          pageSize: pageSize,
          total: totalCount,
          showSizeChanger: true,
          showQuickJumper: true,
          showTotal: (total) => `共 ${total} 条`,
          pageSizeOptions: ["10", "25", "50"],
          onChange: (page, size) => {
            setCurrentPage(page);
            setPageSize(size);
          },
        }}
        scroll={{ x: "max-content" }}
      />

      <FilePickerModal
        open={uploadModalOpen}
        onOpenChange={setUploadModalOpen}
        onSubmit={handleUploadSubmit}
        title="添加文件"
        confirmText="确认上传"
      />
    </div>
  );
}

