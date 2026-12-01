// 纯 Canvas 2D 图渲染：无 WebGL 依赖，兼容性最好。
// 封装布局 + 绘制 + 交互（缩放/平移/拖拽/点选），组件只管数据与回调。
import { forceLayout, type Pos } from './graph';

export interface CanvasNodeData {
  key: string;
  label: string;
  type: string;
}

export interface CanvasEdgeData {
  source: string;
  target: string;
  predicate: string;
  factId: string;
}

export interface CanvasHandlers {
  onSelect: (key: string) => void;
}

const LAYOUT_W = 1200;
const LAYOUT_H = 800;

interface DragState {
  mode: 'node' | 'pan';
  key?: string;
  px: number;
  py: number;
  sx: number;
  sy: number;
  ox: number;
  oy: number;
  moved: boolean;
}

export class CanvasGraph {
  private canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  private dpr = 1;
  private nodes: CanvasNodeData[] = [];
  private edges: CanvasEdgeData[] = [];
  private positions: Record<string, Pos> = {};
  private view = { x: 0, y: 0, k: 1 };
  private colorFor: (t: string) => string = () => '#94a3b8';
  private onSelect: (key: string) => void = () => {};
  private selectedKey: string | null = null;
  private hoverKey: string | null = null;
  private pathKeys: string[] = [];
  private pathEdgeIds: Set<string> = new Set();
  private showLabels = true;
  private drag: DragState | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private dashOffset = 0;
  private rafId: number | null = null;

  constructor(private container: HTMLElement) {
    this.canvas = document.createElement('canvas');
    this.canvas.style.width = '100%';
    this.canvas.style.height = '100%';
    this.canvas.style.display = 'block';
    this.canvas.style.touchAction = 'none';
    this.canvas.style.cursor = 'grab';
    container.appendChild(this.canvas);
    this.ctx = this.canvas.getContext('2d')!;
    this.resize();
    this.bindEvents();
    if (typeof ResizeObserver !== 'undefined') {
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(container);
    }
  }

  private get w(): number {
    return this.container.clientWidth || 800;
  }
  private get h(): number {
    return this.container.clientHeight || 600;
  }

  private resize(): void {
    this.dpr = window.devicePixelRatio || 1;
    this.canvas.width = this.w * this.dpr;
    this.canvas.height = this.h * this.dpr;
    this.draw();
  }

  setData(nodes: CanvasNodeData[], edges: CanvasEdgeData[], colorFor: (t: string) => string, handlers: CanvasHandlers): void {
    this.nodes = nodes;
    this.edges = edges;
    this.colorFor = colorFor;
    this.onSelect = handlers.onSelect;
    this.relayout();
  }

  setHighlight(selectedKey: string | null, pathKeys: string[], pathEdgeIds: Set<string>): void {
    this.selectedKey = selectedKey;
    this.pathKeys = pathKeys;
    this.pathEdgeIds = pathEdgeIds;
    this.ensureAnimation();
    this.draw();
  }

  private ensureAnimation(): void {
    const hasPath = this.pathKeys.length > 0;
    if (hasPath && this.rafId === null) {
      const tick = () => {
        this.dashOffset = (this.dashOffset + 0.5) % 16;
        this.draw();
        this.rafId = requestAnimationFrame(tick);
      };
      this.rafId = requestAnimationFrame(tick);
    } else if (!hasPath && this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  setShowLabels(show: boolean): void {
    this.showLabels = show;
    this.draw();
  }

  private relayout(): void {
    this.positions = forceLayout(
      this.nodes.map((n) => n.key),
      this.edges.map((e) => ({ source: e.source, target: e.target })),
      LAYOUT_W,
      LAYOUT_H,
    );
    this.fitView();
  }

  fitView(): void {
    const keys = Object.keys(this.positions);
    if (keys.length === 0) {
      this.draw();
      return;
    }
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const key of keys) {
      const p = this.positions[key];
      minX = Math.min(minX, p.x);
      maxX = Math.max(maxX, p.x);
      minY = Math.min(minY, p.y);
      maxY = Math.max(maxY, p.y);
    }
    const bw = Math.max(maxX - minX, 1);
    const bh = Math.max(maxY - minY, 1);
    const pad = 50;
    const k = Math.min(this.w / (bw + pad * 2), this.h / (bh + pad * 2), 3);
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    this.view = { x: this.w / 2 - k * cx, y: this.h / 2 - k * cy, k };
    this.draw();
  }

  zoomIn(): void {
    this.zoomAt(1.25, this.w / 2, this.h / 2);
  }

  zoomOut(): void {
    this.zoomAt(0.8, this.w / 2, this.h / 2);
  }

  private zoomAt(factor: number, sx: number, sy: number): void {
    const k2 = Math.max(0.05, Math.min(20, this.view.k * factor));
    this.view = {
      k: k2,
      x: sx - k2 * ((sx - this.view.x) / this.view.k),
      y: sy - k2 * ((sy - this.view.y) / this.view.k),
    };
    this.draw();
  }

  private bindEvents(): void {
    this.canvas.addEventListener(
      'wheel',
      (e) => {
        e.preventDefault();
        const rect = this.canvas.getBoundingClientRect();
        this.zoomAt(e.deltaY < 0 ? 1.1 : 0.9, e.clientX - rect.left, e.clientY - rect.top);
      },
      { passive: false },
    );

    this.canvas.addEventListener('pointerdown', (e) => {
      const rect = this.canvas.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      const key = this.hitTest(sx, sy);
      if (key) {
        const p = this.positions[key];
        this.drag = { mode: 'node', key, px: p.x, py: p.y, sx, sy, ox: 0, oy: 0, moved: false };
      } else {
        this.drag = { mode: 'pan', sx, sy, ox: this.view.x, oy: this.view.y, px: 0, py: 0, moved: false };
      }
      this.canvas.setPointerCapture(e.pointerId);
    });

    this.canvas.addEventListener('pointermove', (e) => {
      const rect = this.canvas.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      const d = this.drag;
      if (d) {
        if (d.mode === 'pan') {
          this.view = { ...this.view, x: d.ox + (sx - d.sx), y: d.oy + (sy - d.sy) };
        } else if (d.mode === 'node' && d.key) {
          const dx = (sx - d.sx) / this.view.k;
          const dy = (sy - d.sy) / this.view.k;
          this.positions[d.key] = { x: d.px + dx, y: d.py + dy };
        }
        if (Math.hypot(sx - d.sx, sy - d.sy) > 3) d.moved = true;
        this.draw();
      } else {
        const key = this.hitTest(sx, sy);
        this.canvas.style.cursor = key ? 'pointer' : 'grab';
        if (key !== this.hoverKey) {
          this.hoverKey = key;
          this.draw();
        }
      }
    });

    const end = (e: PointerEvent) => {
      const d = this.drag;
      if (d && !d.moved && d.mode === 'node' && d.key) {
        this.onSelect(d.key);
      }
      this.drag = null;
    };
    this.canvas.addEventListener('pointerup', end);
    this.canvas.addEventListener('pointercancel', end);
  }

  private hitTest(sx: number, sy: number): string | null {
    for (const n of this.nodes) {
      const p = this.positions[n.key];
      if (!p) continue;
      const nx = this.view.x + this.view.k * p.x;
      const ny = this.view.y + this.view.k * p.y;
      const r = 23 * this.view.k + 4;
      if (Math.hypot(sx - nx, sy - ny) <= r) return n.key;
    }
    return null;
  }

  private draw(): void {
    const ctx = this.ctx;
    const w = this.w;
    const h = this.h;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const { x, y, k } = this.view;
    const tx = (wx: number) => x + k * wx;
    const ty = (wy: number) => y + k * wy;

    const pathSet = new Set(this.pathKeys);
    const neighborSet = new Set<string>();
    if (this.selectedKey) {
      for (const e of this.edges) {
        if (e.source === this.selectedKey) neighborSet.add(e.target);
        if (e.target === this.selectedKey) neighborSet.add(e.source);
      }
    }

    const nodeRadius = (key: string) => {
      const isSel = this.selectedKey === key;
      const onPath = pathSet.has(key);
      return isSel ? 24 : onPath ? 23 : 20;
    };

    // 边 + 箭头
    for (const e of this.edges) {
      const a = this.positions[e.source];
      const b = this.positions[e.target];
      if (!a || !b) continue;
      const onPath = this.pathEdgeIds.has(e.factId);
      const incident =
        !!this.selectedKey && (e.source === this.selectedKey || e.target === this.selectedKey);
      const x1 = tx(a.x);
      const y1 = ty(a.y);
      const x2 = tx(b.x);
      const y2 = ty(b.y);
      const angle = Math.atan2(y2 - y1, x2 - x1);
      const targetR = nodeRadius(e.target) * k;
      const ex = x2 - Math.cos(angle) * targetR;
      const ey = y2 - Math.sin(angle) * targetR;
      const color = onPath ? '#f97316' : incident ? '#94a3b8' : '#cbd5e1';
      ctx.globalAlpha = this.selectedKey && !onPath && !incident ? 0.15 : 1;
      ctx.strokeStyle = color;
      ctx.lineWidth = onPath ? 3 : incident ? 1.5 : 1;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(ex, ey);
      if (onPath) {
        // 路径边：虚线流动动画，表现方向。
        ctx.setLineDash([7, 9]);
        ctx.lineDashOffset = -this.dashOffset;
      }
      ctx.stroke();
      ctx.setLineDash([]);
      // 箭头（指向目标节点）
      const arrowLen = onPath ? Math.max(9, 11 * k) : Math.max(6, 7 * k);
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.moveTo(ex, ey);
      ctx.lineTo(ex - arrowLen * Math.cos(angle - Math.PI / 6), ey - arrowLen * Math.sin(angle - Math.PI / 6));
      ctx.lineTo(ex - arrowLen * Math.cos(angle + Math.PI / 6), ey - arrowLen * Math.sin(angle + Math.PI / 6));
      ctx.closePath();
      ctx.fill();
      ctx.globalAlpha = 1;
      if (this.showLabels && (onPath || k > 0.35)) {
        ctx.fillStyle = onPath ? '#c2410c' : '#94a3b8';
        ctx.font = '9px system-ui, sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText(e.predicate, (x1 + x2) / 2, (y1 + y2) / 2 - 3);
      }
    }

    // 节点（平面圆）
    for (const n of this.nodes) {
      const p = this.positions[n.key];
      if (!p) continue;
      const sx = tx(p.x);
      const sy = ty(p.y);
      const isSel = this.selectedKey === n.key;
      const isHover = this.hoverKey === n.key;
      const isNeighbor = neighborSet.has(n.key);
      const onPath = pathSet.has(n.key);
      const r = nodeRadius(n.key) * k;
      const dimmed = !!this.selectedKey && !isSel && !isNeighbor && !onPath;
      ctx.globalAlpha = dimmed ? 0.2 : 1;
      ctx.beginPath();
      ctx.arc(sx, sy, r, 0, Math.PI * 2);
      ctx.fillStyle = this.colorFor(n.type); // 节点保持类型配色
      ctx.fill();
      ctx.strokeStyle = isSel ? '#111827' : onPath ? '#f97316' : 'rgba(255,255,255,0.7)';
      ctx.lineWidth = isSel ? 2.5 : onPath ? 3 : 1.5;
      ctx.stroke();
      ctx.globalAlpha = 1;

      if (isSel || isHover || onPath || k > 0.6 || this.nodes.length <= 60) {
        ctx.fillStyle = isSel ? '#111827' : '#334155';
        ctx.font = `${isSel ? 'bold 12px' : '11px'} system-ui, sans-serif`;
        ctx.textAlign = 'center';
        ctx.fillText(n.label, sx, sy - r - 4);
      }
    }
  }

  destroy(): void {
    this.resizeObserver?.disconnect();
    if (this.rafId !== null) cancelAnimationFrame(this.rafId);
    this.canvas.remove();
  }
}
