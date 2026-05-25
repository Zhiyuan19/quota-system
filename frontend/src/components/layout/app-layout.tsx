"use client";

import { motion } from "framer-motion";
import { usePathname } from "next/navigation";
import { Sidebar } from "./sidebar";

interface AppLayoutProps {
  children: React.ReactNode;
}

export function AppLayout({ children }: AppLayoutProps) {
  const pathname = usePathname();
  const hideSidebar = pathname.startsWith("/quota");

  return (
    <div className="relative flex h-screen overflow-hidden bg-background">
      {/* Background grid pattern (visible in dark mode) */}
      <div className="grid-pattern" />

      {!hideSidebar && <Sidebar />}

      <motion.main
        className="relative flex flex-1 flex-col overflow-hidden"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ duration: 0.3 }}
      >
        {children}
      </motion.main>
    </div>
  );
}
