"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import { FundOutlined } from "@ant-design/icons";
import {
  Plus,
  Search,
  Compass,
  PanelLeftClose,
  PanelLeft,
  PenTool,
  ChevronLeft,
  LayoutDashboard,
  FolderOpen,
  Trash2,
  Briefcase,
  ChevronDown,
} from "lucide-react";
import { useState } from "react";

import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { UserMenu } from "./user-menu";
import { ChatConversations } from "@/components/chat-x";
import { SearchDialog } from "@/components/chat/search-dialog";

export function Sidebar() {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [projectMenuOpen, setProjectMenuOpen] = useState(false);

  const isConsultMode = pathname.startsWith("/consult");
  const isProjectActive =
    pathname.startsWith("/consult/project") ||
    pathname.startsWith("/consult/project-list") ||
    pathname.startsWith("/consult/tasks");

  // Auto-expand project submenu when on a project page
  const projectOpen = projectMenuOpen || isProjectActive;

  return (
    <motion.aside
      className={cn(
        "relative flex h-full flex-col border-r bg-card/50 backdrop-blur-sm",
        "transition-colors duration-300"
      )}
      initial={false}
      animate={{ width: collapsed ? 64 : 310 }}
      transition={{ duration: 0.3, ease: [0.25, 0.46, 0.45, 0.94] }}
    >
      {/* Subtle gradient overlay */}
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-primary/5 via-transparent to-transparent" />

      {/* Header */}
      <div className="relative flex h-14 items-center justify-between px-3">
        <AnimatePresence mode="wait">
          {!collapsed && (
            <motion.div
              initial={{ opacity: 0, x: -10 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: -10 }}
              transition={{ duration: 0.2 }}
            >
              {isConsultMode ? (
                <Link
                  href="/"
                  className="flex items-center gap-1 text-muted-foreground hover:text-foreground transition-colors"
                >
                  <ChevronLeft className="h-4 w-4" />
                  <span className="font-semibold text-foreground">
                    AI咨询
                  </span>
                </Link>
              ) : (
                <Link href="/" className="flex items-center gap-2">
                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary">
                    <span className="text-sm font-bold text-primary-foreground">
                      T
                    </span>
                  </div>
                  <span className="font-semibold">TeleChat</span>
                </Link>
              )}
            </motion.div>
          )}
        </AnimatePresence>

        <Button
          variant="ghost"
          size="icon"
          onClick={() => setCollapsed(!collapsed)}
          className={cn(
            "transition-colors hover:bg-primary/10",
            collapsed && "mx-auto"
          )}
        >
          {collapsed ? (
            <PanelLeft className="h-4 w-4" />
          ) : (
            <PanelLeftClose className="h-4 w-4" />
          )}
        </Button>
      </div>

      <Separator className="opacity-50" />

      {isConsultMode ? (
        /* ==================== Consult Navigation ==================== */
        <>
          <div className="relative flex flex-col gap-1 p-2">
            <NavButton
              href="/consult"
              icon={<LayoutDashboard className="h-4 w-4" />}
              label="首页"
              isActive={pathname === "/consult"}
              collapsed={collapsed}
            />

            {/* 项目管理 — collapsible submenu */}
            <div>
              <button
                onClick={() => setProjectMenuOpen(!projectMenuOpen)}
                className={cn(
                  "group relative flex w-full items-center rounded-lg px-3 py-2 text-sm transition-colors",
                  collapsed && "justify-center px-2",
                  isProjectActive
                    ? "bg-primary/10 text-primary"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                )}
              >
                {isProjectActive && (
                  <motion.div
                    layoutId="activeIndicator"
                    className="absolute left-0 top-1/2 h-5 w-1 -mt-2.5 rounded-r-full bg-primary"
                    initial={false}
                    transition={{ type: "spring", stiffness: 500, damping: 30 }}
                  />
                )}
                <span
                  className={cn(isProjectActive && "text-primary")}
                >
                  <Briefcase className="h-4 w-4" />
                </span>
                <AnimatePresence>
                  {!collapsed && (
                    <motion.span
                      initial={{ opacity: 0, width: 0 }}
                      animate={{ opacity: 1, width: "auto" }}
                      exit={{ opacity: 0, width: 0 }}
                      className="ml-2 flex flex-1 items-center justify-between overflow-hidden whitespace-nowrap"
                    >
                      <span>项目管理</span>
                      <ChevronDown
                        className={cn(
                          "h-3.5 w-3.5 transition-transform duration-200",
                          projectOpen && "rotate-180"
                        )}
                      />
                    </motion.span>
                  )}
                </AnimatePresence>
              </button>

              <AnimatePresence>
                {projectOpen && !collapsed && (
                  <motion.div
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: "auto", opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{ duration: 0.2 }}
                    className="overflow-hidden"
                  >
                    <div className="ml-4 mt-1 flex flex-col gap-1 border-l-2 border-border pl-3">
                      <SubNavButton
                        href="/consult/project"
                        label="项目总览"
                        isActive={pathname === "/consult/project"}
                      />
                      <SubNavButton
                        href="/consult/project-list"
                        label="项目列表"
                        isActive={pathname === "/consult/project-list"}
                      />
                      <SubNavButton
                        href="/consult/tasks"
                        label="任务及待办事项"
                        isActive={pathname === "/consult/tasks"}
                      />
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>

            <NavButton
              href="/consult/search"
              icon={<Search className="h-4 w-4" />}
              label="调研辅助"
              isActive={pathname.startsWith("/consult/search")}
              collapsed={collapsed}
            />
            <NavButton
              href="/consult/new"
              icon={<PenTool className="h-4 w-4" />}
              label="AI写作"
              isActive={
                pathname.startsWith("/consult/new") ||
                pathname.startsWith("/consult/editor-tiptap")
              }
              collapsed={collapsed}
            />
            <NavButton
              href="/consult/record"
              icon={<FolderOpen className="h-4 w-4" />}
              label="个人资料库"
              isActive={pathname.startsWith("/consult/record")}
              collapsed={collapsed}
            />
            <NavButton
              href="/consult/recycle"
              icon={<Trash2 className="h-4 w-4" />}
              label="回收站"
              isActive={pathname.startsWith("/consult/recycle")}
              collapsed={collapsed}
            />
          </div>

          {/* Spacer to push user menu to bottom */}
          <div className="flex-1" />
        </>
      ) : (
        /* ==================== Global Navigation ==================== */
        <>
          {/* Navigation */}
          <div className="relative flex flex-col gap-1 p-2">
            <NavButton
              href="/"
              icon={<Plus className="h-4 w-4" />}
              label="新建任务"
              isActive={pathname === "/"}
              collapsed={collapsed}
            />
            <NavButton
              href="/knowledgebase"
              icon={<FundOutlined className="h-4 w-4" />}
              label="知识库"
              isActive={pathname === "/knowledgebase"}
              collapsed={collapsed}
            />
            <NavButton
              icon={<Search className="h-4 w-4" />}
              label="搜索"
              collapsed={collapsed}
              onClick={() => setSearchOpen(true)}
            />
          </div>

          <SearchDialog open={searchOpen} onOpenChange={setSearchOpen} />

          <Separator className="opacity-50" />

          {/* Experts Section */}
          <div className="relative p-2">
            <AnimatePresence>
              {!collapsed && (
                <motion.p
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  className="mb-2 px-2 text-xs font-medium text-muted-foreground"
                >
                  应用广场
                </motion.p>
              )}
            </AnimatePresence>
            <NavButton
              href="/experts"
              icon={<Compass className="h-4 w-4" />}
              label="探索"
              collapsed={collapsed}
              badge="New"
            />
            <NavButton
              href="/consult"
              icon={<PenTool className="h-4 w-4" />}
              label="AI咨询"
              isActive={pathname.startsWith("/consult")}
              collapsed={collapsed}
            />
            <NavButton
              href="/quota"
              icon={<FundOutlined className="h-4 w-4" />}
              label="概预算"
              isActive={pathname.startsWith("/quota")}
              collapsed={collapsed}
            />
          </div>

          <Separator className="opacity-50" />

          {/* Conversations Section */}
          <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden px-2 py-2">
            <AnimatePresence>
              {!collapsed && (
                <motion.p
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  className="mb-2 px-1 text-xs font-medium text-muted-foreground"
                >
                  任务记录
                </motion.p>
              )}
            </AnimatePresence>
            {collapsed ? (
              <p className="p-4 text-center text-xs text-muted-foreground">
                ...
              </p>
            ) : (
              <ChatConversations />
            )}
          </div>
        </>
      )}

      <Separator className="opacity-50" />

      {/* User Menu */}
      <div className="relative p-2">
        <UserMenu collapsed={collapsed} />
      </div>
    </motion.aside>
  );
}

// ==================== NavButton (unchanged) ====================

interface NavButtonProps {
  href?: string;
  icon: React.ReactNode;
  label: string;
  isActive?: boolean;
  collapsed?: boolean;
  badge?: string;
  onClick?: () => void;
}

function NavButton({
  href,
  icon,
  label,
  isActive,
  collapsed,
  badge,
  onClick,
}: NavButtonProps) {
  const content = (
    <div
      className={cn(
        "group relative flex items-center rounded-lg px-3 py-2 text-sm transition-colors",
        collapsed && "justify-center px-2",
        isActive
          ? "bg-primary/10 text-primary"
          : "text-muted-foreground hover:bg-muted hover:text-foreground"
      )}
    >
      {/* Active indicator */}
      {isActive && (
        <motion.div
          layoutId="activeIndicator"
          className="absolute left-0 top-1/2 h-5 w-1 -mt-2.5 rounded-r-full bg-primary"
          initial={false}
          transition={{ type: "spring", stiffness: 500, damping: 30 }}
        />
      )}

      <span className={cn(isActive && "text-primary")}>{icon}</span>

      <AnimatePresence>
        {!collapsed && (
          <motion.span
            initial={{ opacity: 0, width: 0 }}
            animate={{ opacity: 1, width: "auto" }}
            exit={{ opacity: 0, width: 0 }}
            className="ml-2 overflow-hidden whitespace-nowrap"
          >
            {label}
          </motion.span>
        )}
      </AnimatePresence>

      {badge && !collapsed && (
        <span className="ml-auto rounded bg-primary px-1.5 py-0.5 text-xs text-primary-foreground">
          {badge}
        </span>
      )}
    </div>
  );

  if (href) {
    return (
      <Link href={href} className="block">
        {content}
      </Link>
    );
  }

  return (
    <button onClick={onClick} className="w-full text-left">
      {content}
    </button>
  );
}

// ==================== SubNavButton (for project submenu) ====================

interface SubNavButtonProps {
  href: string;
  label: string;
  isActive?: boolean;
}

function SubNavButton({ href, label, isActive }: SubNavButtonProps) {
  return (
    <Link
      href={href}
      className={cn(
        "rounded-md px-3 py-1.5 text-xs transition-colors",
        isActive
          ? "bg-primary/10 font-medium text-primary"
          : "text-muted-foreground hover:bg-muted hover:text-foreground"
      )}
    >
      {label}
    </Link>
  );
}
