"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import {
  SigmaContainer,
  useLoadGraph,
  useSigma,
  useRegisterEvents,
  useSetSettings,
} from "@react-sigma/core";
import Graph from "graphology";
import forceAtlas2 from "graphology-layout-forceatlas2";
import "@react-sigma/core/lib/style.css";
import { get_llm_wiki_graph, type GraphNode, type GraphEdge } from "@/lib/api/consult";
import { Loader2, AlertCircle } from "lucide-react";

interface KnowledgeGraphProps {
  datasetId: string;
}

// LLM Wiki color scheme
const NODE_COLORS: Record<string, string> = {
  concept: "#c084fc",       // 紫色
  entity: "#60a5fa",        // 蓝色
  source: "#fb923c",        // 橙色
  query: "#4ade80",         // 绿色
  synthesis: "#f87171",     // 红色
  overview: "#facc15",      // 黄色
  comparison: "#2dd4bf",    // 青色
  finding: "#a855f7",       // 紫色
  thesis: "#f43f5e",        // 玫红
  methodology: "#14b8a6",   // 青色
  index: "#94a3b8",         // 灰色
  log: "#94a3b8",           // 灰色
  default: "#94a3b8",       // 灰色
};

function getNodeColor(nodeType: string): string {
  return NODE_COLORS[nodeType] || NODE_COLORS.default;
}

// 自适应密度缩放
const BASE_NODE_SIZE = 8;
const MAX_NODE_SIZE = 28;

function computeNodeSize(linkCount: number, maxLinks: number, nodeCount: number): number {
  if (maxLinks === 0) return BASE_NODE_SIZE;
  const ratio = linkCount / maxLinks;
  const size = BASE_NODE_SIZE + Math.sqrt(ratio) * (MAX_NODE_SIZE - BASE_NODE_SIZE);
  // 节点数 > 150 时按 sqrt(150 / n) 缩小，最低 0.35x
  const densityScale = nodeCount > 150 ? Math.sqrt(150 / nodeCount) : 1;
  return size * Math.max(densityScale, 0.35);
}

// 自适应 FA2 迭代次数
function getLayoutIterations(nodeCount: number): number {
  if (nodeCount <= 250) return 140;
  if (nodeCount <= 600) return 90;
  if (nodeCount <= 1200) return 65;
  return 40;
}

// 交互反馈处理
function GraphEvents({
  hoveredNode,
  setHoveredNode,
}: {
  hoveredNode: string | null;
  setHoveredNode: (n: string | null) => void;
}) {
  const sigma = useSigma();
  const registerEvents = useRegisterEvents();
  const setSettings = useSetSettings();
  const connectedRef = useRef<Set<string>>(new Set());

  // 悬停状态变化时更新 nodeReducer / edgeReducer
  useEffect(() => {
    const graph = sigma.getGraph();

    if (!hoveredNode) {
      setSettings({
        nodeReducer: (_node: string, data: any) => data,
        edgeReducer: (_edge: string, data: any) => data,
      });
      return;
    }

    // 计算与悬停节点相连的节点集
    const connected = new Set<string>();
    graph.forEachNeighbor(hoveredNode, (n: string) => connected.add(n));
    connected.add(hoveredNode);
    connectedRef.current = connected;

    setSettings({
      nodeReducer: (node: string, data: any) => {
        if (node === hoveredNode) {
          // 悬停节点放大 1.4x
          return {
            ...data,
            size: (data.size || BASE_NODE_SIZE) * 1.4,
          };
        }
        if (!connected.has(node)) {
          // 非关联节点缩小并灰色
          return {
            ...data,
            size: (data.size || BASE_NODE_SIZE) * 0.6,
            color: "#94a3b8",
            label: "",
          };
        }
        return data;
      },
      edgeReducer: (edge: string, data: any) => {
        const [src, tgt] = graph.extremities(edge);
        if (src === hoveredNode || tgt === hoveredNode) {
          // 关联边加深加粗
          return {
            ...data,
            color: "#475569",
            size: Math.max(data.size || 1, 2.5),
          };
        }
        // 非关联边淡化
        return {
          ...data,
          color: "#cbd5e1",
          size: Math.min(data.size || 1, 0.4),
        };
      },
    });
  }, [hoveredNode, sigma, setSettings]);

  // 注册鼠标事件
  useEffect(() => {
    registerEvents({
      enterNode: (e) => setHoveredNode(e.node),
      leaveNode: () => setHoveredNode(null),
    });
  }, [registerEvents, setHoveredNode]);

  return null;
}

function GraphLoader({ nodes, edges }: { nodes: GraphNode[]; edges: GraphEdge[] }) {
  const loadGraph = useLoadGraph();
  const [hoveredNode, setHoveredNode] = useState<string | null>(null);

  useEffect(() => {
    const graph = new Graph();

    // 只保留有连线的节点
    const edgeNodeIds = new Set<string>();
    edges.forEach((e) => {
      edgeNodeIds.add(e.source);
      edgeNodeIds.add(e.target);
    });
    const validNodes = nodes.filter((n) => edgeNodeIds.has(n.id));

    // 计算最大链接数用于大小缩放
    const allLinkCounts = validNodes
      .map((n) => n.linkCount || 0)
      .filter((c) => c > 0);
    const maxLinks = allLinkCounts.length > 0 ? Math.max(...allLinkCounts) : 0;
    const nodeCount = validNodes.length;

    // 添加节点
    validNodes.forEach((n) => {
      try {
        graph.addNode(n.id, {
          label: n.label,
          size: computeNodeSize(n.linkCount || 0, maxLinks, nodeCount),
          color: getNodeColor(n.nodeType || ""),
          path: n.path,
        });
      } catch {
        // ignore duplicate nodes
      }
    });

    // 计算最大边权重
    const maxWeight = edges.length > 0 ? Math.max(...edges.map((e) => e.weight)) : 0;

    // 添加边（权重越高 → 越粗越深）
    edges.forEach((e) => {
      if (!graph.hasNode(e.source) || !graph.hasNode(e.target)) return;
      const normalized = maxWeight > 0 ? e.weight / maxWeight : 0;
      const size = 0.3 + normalized * 1.2;             // 0.3 ~ 1.5px（默认细线）
      const alpha = Math.round(20 + normalized * 80);   // 20 ~ 100（默认半透明）
      try {
        graph.addEdge(e.source, e.target, {
          weight: e.weight,
          size,
          color: `rgba(100,116,139,${alpha / 255})`,
        });
      } catch {
        // ignore invalid edges
      }
    });

    // 移除孤立节点
    graph.forEachNode((node) => {
      if (graph.degree(node) === 0) graph.dropNode(node);
    });

    // 初始圆形布局
    const order = graph.order;
    const radius = Math.max(200, order * 15);
    let i = 0;
    graph.forEachNode((node) => {
      const angle = (2 * Math.PI * i) / order;
      graph.setNodeAttribute(node, "x", radius * Math.cos(angle));
      graph.setNodeAttribute(node, "y", radius * Math.sin(angle));
      i++;
    });

    // ForceAtlas2 — 自适应迭代次数
    const iterations = getLayoutIterations(order);
    forceAtlas2.assign(graph, {
      iterations,
      settings: {
        gravity: 1,
        scalingRatio: 20,
        slowDown: 1,
        edgeWeightInfluence: 0.5,
        linLogMode: true,
        outboundAttractionDistribution: true,
        barnesHutOptimize: order > 600, // 大图启用 Barnes-Hut 优化
      },
    });

    loadGraph(graph);
  }, [nodes, edges, loadGraph]);

  return (
    <GraphEvents hoveredNode={hoveredNode} setHoveredNode={setHoveredNode} />
  );
}

export function KnowledgeGraph({ datasetId }: KnowledgeGraphProps) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [nodes, setNodes] = useState<GraphNode[]>([]);
  const [edges, setEdges] = useState<GraphEdge[]>([]);
  const [nodeCount, setNodeCount] = useState(0);
  const [edgeCount, setEdgeCount] = useState(0);

  const fetchGraph = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await get_llm_wiki_graph(datasetId);
      if (!data) {
        setError("获取图谱数据失败");
        return;
      }
      if (!data.success) {
        setError(data.error || "获取图谱数据失败");
        return;
      }
      const n = data.nodes || [];
      const e = data.edges || [];
      setNodes(n);
      setEdges(e);
      setNodeCount(n.length);
      setEdgeCount(e.length);
    } catch {
      setError("获取图谱数据失败");
    } finally {
      setLoading(false);
    }
  }, [datasetId]);

  useEffect(() => {
    fetchGraph();
  }, [fetchGraph]);

  if (loading) {
    return (
      <div className="flex h-[500px] items-center justify-center">
        <div className="flex flex-col items-center gap-2 text-muted-foreground">
          <Loader2 className="h-8 w-8 animate-spin" />
          <span className="text-sm">加载知识图谱中...</span>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex h-[500px] items-center justify-center">
        <div className="flex flex-col items-center gap-2 text-muted-foreground">
          <AlertCircle className="h-8 w-8 text-destructive" />
          <span className="text-sm">{error}</span>
        </div>
      </div>
    );
  }

  if (nodes.length === 0) {
    return (
      <div className="flex h-[500px] items-center justify-center">
        <div className="text-sm text-muted-foreground">暂无知识图谱数据</div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2 px-6 pb-6">
      <div className="flex items-center gap-4 text-xs text-muted-foreground">
        <span>节点数: {nodeCount}</span>
        <span>连接数: {edgeCount}</span>
        <div className="flex items-center gap-3 ml-auto">
          {Object.entries(NODE_COLORS).map(([type, color]) => (
            <span key={type} className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
              {type}
            </span>
          ))}
        </div>
      </div>
      <div className="h-[500px] rounded-lg border bg-white">
        <SigmaContainer style={{ height: "100%", width: "100%" }}>
          <GraphLoader nodes={nodes} edges={edges} />
        </SigmaContainer>
      </div>
    </div>
  );
}
