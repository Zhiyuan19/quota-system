"use client";

import { useState, useEffect } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { ChevronRight, Brain } from "lucide-react";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { cn } from "@/lib/utils";

interface ThinkingProcessProps {
  content: string;
  isStreaming?: boolean;
}

export function ThinkingProcess({
  content,
  isStreaming,
}: ThinkingProcessProps) {
  const [open, setOpen] = useState(!!isStreaming);

  useEffect(() => {
    if (isStreaming) {
      setOpen(true);
    }
  }, [isStreaming]);

  return (
    <Collapsible open={open} onOpenChange={setOpen} className="mb-3">
      <CollapsibleTrigger className="group flex items-center gap-2 text-sm transition-colors hover:text-foreground">
        {/* Animated icon */}
        <motion.div
          className={cn(
            "flex h-6 w-6 items-center justify-center rounded-md",
            isStreaming
              ? "bg-primary/20 text-primary"
              : "bg-muted text-muted-foreground"
          )}
          animate={
            isStreaming
              ? {
                  scale: [1, 1.1, 1],
                  opacity: [0.7, 1, 0.7],
                }
              : {}
          }
          transition={{
            duration: 1.5,
            repeat: Infinity,
            ease: "easeInOut",
          }}
        >
          <Brain className="h-3.5 w-3.5" />
        </motion.div>

        <span className="font-medium text-primary">思考过程</span>

        {isStreaming && (
          <motion.div
            className="flex gap-0.5"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
          >
            {[0, 1, 2].map((i) => (
              <motion.span
                key={i}
                className="h-1.5 w-1.5 rounded-full bg-primary"
                animate={{
                  opacity: [0.3, 1, 0.3],
                  scale: [0.8, 1, 0.8],
                }}
                transition={{
                  duration: 1,
                  repeat: Infinity,
                  delay: i * 0.2,
                }}
              />
            ))}
          </motion.div>
        )}

        <motion.div
          animate={{ rotate: open ? 90 : 0 }}
          transition={{ duration: 0.2 }}
        >
          <ChevronRight className="h-4 w-4 text-muted-foreground transition-colors group-hover:text-foreground" />
        </motion.div>
      </CollapsibleTrigger>

      <AnimatePresence>
        {open && (
          <CollapsibleContent forceMount asChild>
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.2 }}
              className="overflow-hidden"
            >
              <div className="relative mt-2 overflow-hidden rounded-xl border border-border/50 bg-muted/30 p-4">
                {/* Subtle gradient overlay */}
                <div className="pointer-events-none absolute inset-0 bg-gradient-to-br from-primary/5 via-transparent to-brand-secondary/5" />

                {/* Animated border for streaming */}
                {isStreaming && (
                  <motion.div
                    className="pointer-events-none absolute inset-0 rounded-xl"
                    style={{
                      background:
                        "linear-gradient(90deg, transparent, hsl(var(--primary) / 0.3), transparent)",
                      backgroundSize: "200% 100%",
                    }}
                    animate={{
                      backgroundPosition: ["200% 0", "-200% 0"],
                    }}
                    transition={{
                      duration: 2,
                      repeat: Infinity,
                      ease: "linear",
                    }}
                  />
                )}

                <p className="relative whitespace-pre-wrap text-sm leading-relaxed text-muted-foreground">
                  {content}
                  {isStreaming && (
                    <motion.span
                      className="ml-1 inline-block h-3 w-1 rounded-sm bg-primary"
                      animate={{ opacity: [1, 0.2, 1] }}
                      transition={{ duration: 0.8, repeat: Infinity }}
                    />
                  )}
                </p>
              </div>
            </motion.div>
          </CollapsibleContent>
        )}
      </AnimatePresence>
    </Collapsible>
  );
}
