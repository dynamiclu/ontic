// 知识图谱的纯函数层：把 terms + facts 组装成图，做力导向布局，
// 并提供路径查找 / ego 子图 / 双时态过滤等探索原语。
// 纯 TS、无运行时依赖（不引入 sigma.js / d3），方便零依赖跑起来；之后要更大规模再换引擎。

import type { Fact, Term } from './api';

export interface Pos {
  x: number;
  y: number;
}

export interface GraphNode {
  key: string;
  label: string;
  termType: string;
  term: Term;
}

export interface GraphEdge {
  source: string;
  target: string;
  predicate: string;
  fact: Fact;
}

export interface KnowledgeGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  nodeMap: Map<string, GraphNode>;
}

// ---- 图组装 ----

export function buildGraph(terms: Term[], facts: Fact[]): KnowledgeGraph {
  const nodeMap = new Map<string, GraphNode>();
  const nodes: GraphNode[] = terms.map((t) => {
    const n: GraphNode = { key: t.node_key, label: t.standard_name, termType: t.term_type, term: t };
    nodeMap.set(t.node_key, n);
    return n;
  });
  const keys = new Set(nodeMap.keys());

  // 关系边：object 是字符串且恰好等于某个实体的 node_key。
  const edges: GraphEdge[] = [];
  for (const f of facts) {
    if (typeof f.object === 'string' && keys.has(f.object) && f.subject !== f.object) {
      edges.push({ source: f.subject, target: f.object, predicate: f.predicate, fact: f });
    }
  }
  return { nodes, edges, nodeMap };
}

// 某节点的全部事实（含作为主体与作为客体的关系事实）。
export function factsForNode(key: string, facts: Fact[]): Fact[] {
  return facts.filter((f) => f.subject === key || (typeof f.object === 'string' && f.object === key));
}

// ---- 图遍历 ----

function pushAdj(map: Map<string, string[]>, a: string, b: string): void {
  const list = map.get(a);
  if (list) list.push(b);
  else map.set(a, [b]);
}

export function buildAdjacency(edges: GraphEdge[]): Map<string, string[]> {
  const adj = new Map<string, string[]>();
  for (const e of edges) {
    pushAdj(adj, e.source, e.target);
    pushAdj(adj, e.target, e.source);
  }
  return adj;
}

/** 无向 BFS 最短路径；返回 node_key 序列，找不到返回 null。 */
export function bfsPath(
  adj: Map<string, string[]>,
  source: string,
  target: string,
): string[] | null {
  if (!source || !target) return null;
  if (source === target) return [source];
  if (!adj.has(source) || !adj.has(target)) return null;

  const prev = new Map<string, string>();
  const queue: string[] = [source];
  const visited = new Set<string>([source]);
  while (queue.length) {
    const cur = queue.shift()!;
    for (const nb of adj.get(cur) ?? []) {
      if (visited.has(nb)) continue;
      visited.add(nb);
      prev.set(nb, cur);
      if (nb === target) {
        const path = [target];
        let c = target;
        while (c !== source) {
          c = prev.get(c)!;
          path.unshift(c);
        }
        return path;
      }
      queue.push(nb);
    }
  }
  return null;
}

/** 以 root 为中心的 ego 子图节点集合（含 root，最多 depth 跳）。 */
export function egoNodeKeys(
  adj: Map<string, string[]>,
  root: string,
  depth: number,
): Set<string> {
  const keys = new Set<string>([root]);
  let frontier = new Set<string>([root]);
  for (let d = 0; d < depth; d++) {
    const next = new Set<string>();
    for (const k of frontier) {
      for (const nb of adj.get(k) ?? []) {
        if (!keys.has(nb)) {
          keys.add(nb);
          next.add(nb);
        }
      }
    }
    frontier = next;
    if (frontier.size === 0) break;
  }
  return keys;
}

/** 落在路径上的边（按 fact.id 去重，方向无关）。 */
export function pathEdgeIds(edges: GraphEdge[], path: string[]): Set<string> {
  const ids = new Set<string>();
  if (path.length < 2) return ids;
  for (let i = 0; i < path.length - 1; i++) {
    const a = path[i];
    const b = path[i + 1];
    for (const e of edges) {
      if ((e.source === a && e.target === b) || (e.source === b && e.target === a)) {
        ids.add(e.fact.id);
      }
    }
  }
  return ids;
}

// ---- 双时态 ----

/** 在 atMs 时刻仍有效的事实（valid_from/valid_to 为 null 视为开区间）。 */
export function factsActiveAt(facts: Fact[], atMs: number): Fact[] {
  return facts.filter((f) => {
    const from = f.valid_from ? Date.parse(f.valid_from) : -Infinity;
    const to = f.valid_to ? Date.parse(f.valid_to) : Infinity;
    return atMs >= from && atMs <= to;
  });
}

/** 全部事实的 valid_from/valid_to 时间范围；没有任何时间数据返回 null。 */
export function temporalBounds(facts: Fact[]): { min: number; max: number } | null {
  let min = Infinity;
  let max = -Infinity;
  let any = false;
  for (const f of facts) {
    for (const raw of [f.valid_from, f.valid_to]) {
      if (!raw) continue;
      const t = Date.parse(raw);
      if (Number.isNaN(t)) continue;
      min = Math.min(min, t);
      max = Math.max(max, t);
      any = true;
    }
  }
  return any ? { min, max } : null;
}

// ---- 力导向布局（Fruchterman-Reingold 变体）----
// 一次性同步计算固定坐标，不做 rAF 连续循环——量级小、无抖动，之后可换引擎。

function clamp(v: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, v));
}

export interface LayoutEdge {
  source: string;
  target: string;
}

/** 通用力导向布局：输入节点 key 集合与边，输出坐标。 */
export function forceLayout(
  keys: string[],
  edges: LayoutEdge[],
  width: number,
  height: number,
): Record<string, Pos> {
  const pos: Record<string, Pos> = {};
  const n = keys.length;
  const cx = width / 2;
  const cy = height / 2;
  const radius = Math.max(140, Math.min(width, height) / 2 - 80);

  keys.forEach((key, i) => {
    if (n === 1) {
      pos[key] = { x: cx, y: cy };
      return;
    }
    const a = (i / n) * Math.PI * 2 - Math.PI / 2;
    pos[key] = { x: cx + radius * Math.cos(a), y: cy + radius * Math.sin(a) };
  });

  if (n <= 1) return pos;

  const iterations = Math.min(400, 120 + n * 12);
  const repulsionK = 80; // 斥力特征距离
  const springK = 120; // 弹簧特征长度
  const step = 0.1;

  for (let it = 0; it < iterations; it++) {
    const disp: Record<string, Pos> = {};
    for (const key of keys) disp[key] = { x: 0, y: 0 };

    // 斥力：两两节点。
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        const a = keys[i];
        const b = keys[j];
        const dx = pos[a].x - pos[b].x;
        const dy = pos[a].y - pos[b].y;
        const d = Math.hypot(dx, dy) || 0.1;
        const force = (repulsionK * repulsionK) / d;
        const fx = (dx / d) * force;
        const fy = (dy / d) * force;
        disp[a].x += fx;
        disp[a].y += fy;
        disp[b].x -= fx;
        disp[b].y -= fy;
      }
    }

    // 弹簧引力：沿边拉近。
    for (const e of edges) {
      const a = e.source;
      const b = e.target;
      if (pos[a] == null || pos[b] == null) continue;
      const dx = pos[b].x - pos[a].x;
      const dy = pos[b].y - pos[a].y;
      const d = Math.hypot(dx, dy) || 0.1;
      const force = (d * d) / springK;
      const fx = (dx / d) * force;
      const fy = (dy / d) * force;
      disp[a].x += fx;
      disp[a].y += fy;
      disp[b].x -= fx;
      disp[b].y -= fy;
    }

    // 居中弱引力 + 冷却。
    const temp = 1 - it / iterations;
    for (const key of keys) {
      disp[key].x += (cx - pos[key].x) * 0.03;
      disp[key].y += (cy - pos[key].y) * 0.03;
      pos[key].x += clamp(disp[key].x * step, -temp * 40, temp * 40);
      pos[key].y += clamp(disp[key].y * step, -temp * 40, temp * 40);
    }
  }
  return pos;
}

export function layoutNodes(
  nodes: GraphNode[],
  edges: GraphEdge[],
  width: number,
  height: number,
): Record<string, Pos> {
  return forceLayout(nodes.map((n) => n.key), edges, width, height);
}

// ---- 类型配色（按 term_type 稳定映射）----

const PALETTE = ['#6366f1', '#0ea5e9', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#14b8a6', '#f97316'];

export function termTypeColor(termType: string, known: string[]): string {
  const idx = known.indexOf(termType);
  if (idx >= 0) return PALETTE[idx % PALETTE.length];
  return '#94a3b8';
}
