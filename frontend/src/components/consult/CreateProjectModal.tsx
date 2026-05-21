"use client";

import { useState, useEffect, useCallback } from "react";
import { Checkbox } from "@/components/ui/checkbox";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { toast } from "sonner";
import { list_uploaded_files } from "@/lib/api/consult";
import { getUsers } from "@/lib/api/users";
import { useAuth } from "@/hooks/use-auth";
import {
  buildFileTree,
  extractFileIdsFromKeys,
  parseConsultProjectCreateResult,
  resolveConsultUsername,
  type FileTreeNode,
} from "@/lib/consult-utils";

interface CreateProjectModalProps {
  open: boolean;
  onCancel: () => void;
  onCreated: (projectId: number | string) => void;
}

export default function CreateProjectModal({
  open,
  onCancel,
  onCreated,
}: CreateProjectModalProps) {
  const { user } = useAuth();
  const username = resolveConsultUsername(user);
  const [projectName, setProjectName] = useState("");
  const [memberType, setMemberType] = useState<"only-me" | "add-members">(
    "only-me"
  );
  const [allUsers, setAllUsers] = useState<string[]>([]);
  const [selectedUsers, setSelectedUsers] = useState<Set<string>>(new Set());
  const [memberSearch, setMemberSearch] = useState("");
  const [fileTree, setFileTree] = useState<FileTreeNode[]>([]);
  const [checkedFileKeys, setCheckedFileKeys] = useState<Set<string>>(
    new Set()
  );
  const [loading, setLoading] = useState(false);

  // Load users and files when modal opens
  const loadData = useCallback(async () => {
    try {
      const [usersRes, filesRes] = await Promise.all([
        getUsers({ pageSize: 10000 }),
        list_uploaded_files({ uploader: username }),
      ]);
      setAllUsers(
        Array.isArray(usersRes.items)
          ? usersRes.items.map((u) => u.username)
          : []
      );
      const body = filesRes as Record<string, unknown>;
      const files: Array<Record<string, unknown>> = Array.isArray(body?.files)
        ? body.files
        : Array.isArray(body?.data)
          ? body.data
          : [];
      setFileTree(
        buildFileTree(
          files as Array<{
            id?: number;
            file_type?: string;
            original_name?: string;
            is_transcribed?: number;
          }>
        )
      );
    } catch {
      setAllUsers([]);
      setFileTree([]);
    }
  }, [username]);

  useEffect(() => {
    if (open) {
      setProjectName("");
      setMemberType("only-me");
      setSelectedUsers(new Set());
      setMemberSearch("");
      setCheckedFileKeys(new Set());
      loadData();
    }
  }, [open, loadData]);

  const handleCreate = async () => {
    if (!projectName.trim()) {
      toast.warning("请输入项目名称");
      return;
    }
    const creator = username.trim();
    if (!creator) {
      toast.error("无法获取当前登录用户，请重新登录后再创建项目");
      return;
    }
    setLoading(true);
    try {
      const { create_project, update_project_member_role } =
        await import("@/lib/api/consult");
      const members =
        memberType === "only-me"
          ? [creator]
          : Array.from(selectedUsers).concat(creator).filter(Boolean);
      const file_ids = extractFileIdsFromKeys(Array.from(checkedFileKeys));
      const resp = await create_project({
        name: projectName.trim(),
        created_by: creator,
        members,
        ai_outline: null,
        file_ids,
      });
      const { projectId, error } = parseConsultProjectCreateResult(
        resp as Record<string, unknown>,
      );
      if (!projectId) {
        toast.error(error || "项目创建失败");
        return;
      }
      // Set creator as owner (van-nav does this after creation)
      try {
        await update_project_member_role(projectId, creator, "owner");
      } catch {
        toast.warning("项目创建成功，但设置创建者权限时出现问题");
      }
      toast.success("项目创建成功！");
      onCreated(projectId);
    } catch (err: unknown) {
      const message =
        err instanceof Error ? err.message : "项目创建接口异常";
      toast.error(message);
    } finally {
      setLoading(false);
    }
  };

  const toggleUser = (name: string) => {
    setSelectedUsers((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  const toggleFileKey = (key: string) => {
    setCheckedFileKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const toggleFileGroup = (node: FileTreeNode) => {
    const childKeys = (node.children || []).map((c) => c.key);
    const allChecked = childKeys.every((k) => checkedFileKeys.has(k));
    setCheckedFileKeys((prev) => {
      const next = new Set(prev);
      childKeys.forEach((k) => {
        if (allChecked) next.delete(k);
        else next.add(k);
      });
      return next;
    });
  };

  return (
    <Dialog open={open} onOpenChange={(open) => !open && onCancel()}>
      <DialogContent className="max-w-2xl p-0">
        <div className="flex flex-col" style={{ maxHeight: "90vh" }}>
          <DialogHeader className="px-6 pt-6 shrink-0">
            <DialogTitle>创建新项目</DialogTitle>
          </DialogHeader>

          <div className="min-h-0 flex-1 overflow-y-auto px-6">
            <div className="space-y-6 py-4">
            {/* Project name */}
            <div className="space-y-2">
              <Label htmlFor="project-name">项目名称</Label>
              <Input
                id="project-name"
                placeholder="请输入项目名称"
                value={projectName}
                onChange={(e) => setProjectName(e.target.value)}
              />
            </div>

            {/* Member type */}
            <div className="space-y-3">
              <Label>成员设置</Label>
              <RadioGroup
                value={memberType}
                onValueChange={(v) =>
                  setMemberType(v as "only-me" | "add-members")
                }
              >
                <div className="flex items-center space-x-2">
                  <RadioGroupItem value="only-me" id="only-me" />
                  <Label htmlFor="only-me" className="cursor-pointer font-normal">
                    仅我自己
                  </Label>
                </div>
                <div className="flex items-center space-x-2">
                  <RadioGroupItem value="add-members" id="add-members" />
                  <Label
                    htmlFor="add-members"
                    className="cursor-pointer font-normal"
                  >
                    添加项目成员
                  </Label>
                </div>
              </RadioGroup>
            </div>

            {/* Member selection */}
            {memberType === "add-members" && (
              <div className="space-y-2">
                <Label>选择成员</Label>
                <Input
                  placeholder="搜索成员..."
                  value={memberSearch}
                  onChange={(e) => setMemberSearch(e.target.value)}
                  className="h-8 text-sm"
                />
                <div className="max-h-48 space-y-1 overflow-y-auto rounded-md border p-3">
                  {(() => {
                    const filtered = allUsers.filter((u) => u !== username);
                    if (allUsers.length === 0) {
                      return (
                        <p className="text-sm text-muted-foreground">
                          暂无可用用户
                        </p>
                      );
                    }
                    if (filtered.length === 0) {
                      return (
                        <p className="text-sm text-muted-foreground">
                          暂无其他用户
                        </p>
                      );
                    }
                    const s = memberSearch.trim().toLowerCase();
                    const searched = s
                      ? filtered.filter((u) =>
                          u.toLowerCase().includes(s)
                        )
                      : filtered;
                    if (searched.length === 0) {
                      return (
                        <p className="text-sm text-muted-foreground">
                          未找到匹配用户
                        </p>
                      );
                    }
                    return searched.map((u) => (
                      <div
                        key={u}
                        className="flex items-center space-x-2 py-1"
                      >
                        <Checkbox
                          id={`user-${u}`}
                          checked={selectedUsers.has(u)}
                          onCheckedChange={() => toggleUser(u)}
                        />
                        <Label
                          htmlFor={`user-${u}`}
                          className="cursor-pointer font-normal text-sm"
                        >
                          {u}
                        </Label>
                      </div>
                    ));
                  })()}
                </div>
              </div>
            )}

            {/* File tree */}
            <div className="space-y-2">
              <Label>关联文件（可选）</Label>
              <div className="max-h-48 space-y-1 overflow-y-auto rounded-md border p-3">
                {fileTree.length === 0 ? (
                  <p className="text-sm text-muted-foreground">
                    暂无已上传文件
                  </p>
                ) : (
                  fileTree.map((group) => (
                    <div key={group.key} className="space-y-1">
                      <div className="flex items-center space-x-2 py-1">
                        <Checkbox
                          id={`group-${group.key}`}
                          checked={Boolean(
                            group.children?.length &&
                              group.children.every((c) =>
                                checkedFileKeys.has(c.key)
                              )
                          )}
                          onCheckedChange={() => toggleFileGroup(group)}
                        />
                        <Label
                          htmlFor={`group-${group.key}`}
                          className="cursor-pointer text-xs font-medium text-muted-foreground"
                        >
                          {group.title}
                        </Label>
                      </div>
                      {group.children?.map((child) => (
                        <div
                          key={child.key}
                          className="ml-6 flex items-center space-x-2 py-0.5"
                        >
                          <Checkbox
                            id={`file-${child.key}`}
                            checked={checkedFileKeys.has(child.key)}
                            onCheckedChange={() => toggleFileKey(child.key)}
                          />
                          <Label
                            htmlFor={`file-${child.key}`}
                            className="cursor-pointer font-normal text-xs"
                          >
                            {child.title}
                          </Label>
                        </div>
                      ))}
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
          </div>

          <DialogFooter className="px-6 pb-6 pt-4 shrink-0">
          <Button variant="outline" onClick={onCancel}>
            取消
          </Button>
          <Button onClick={handleCreate} disabled={loading}>
            {loading ? "创建中..." : "创建项目"}
          </Button>
        </DialogFooter>
        </div>
      </DialogContent>
    </Dialog>
  );
}

