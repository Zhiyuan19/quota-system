"use client";

interface KnowledgeBaseHeaderProps {
  onCreateClick?: () => void;
  title?: string;
  description?: string;
}

export function KnowledgeBaseHeader({
  title = "知识库",
  description = "管理与沉淀你的知识内容，支持后续检索与复用。",
}: KnowledgeBaseHeaderProps) {
  return (
    <div className="flex items-start justify-between px-6 pt-10 pb-6">
      <div>
        <h1 className="text-3xl font-bold">{title}</h1>
        <p className="mt-2 text-muted-foreground">{description}</p>
      </div>
      {/* <Button onClick={onCreateClick}>
        <Plus className="mr-1 h-4 w-4" />
        创建
      </Button> */}
    </div>
  );
}


