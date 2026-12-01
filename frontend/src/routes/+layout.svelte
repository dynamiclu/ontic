<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { auth, currentAccount } from '$lib/api';
  import { to, from } from '$lib/route';

  let { children } = $props();

  let adminOpen = $state(true);
  let mobileMenuOpen = $state(false);
  let sidebarWidth = $state(216);

  const adminItems = [
    { href: '/admin/ontology', label: '本体工作台' },
    { href: '/admin/owl', label: 'OWL 互操作' },
    { href: '/admin/entities', label: '实体浏览' },
    { href: '/admin/documents', label: '文档库' },
    { href: '/admin/explorer', label: '知识浏览器' },
    { href: '/admin/reasoning', label: '推理工作台' },
    { href: '/admin/decisions', label: '决策智能' },
    { href: '/admin/quality', label: '冲突与消解' },
    { href: '/admin/review', label: '审核工作台' },
    { href: '/admin/query', label: '推理查询' },
    { href: '/admin/actions', label: '动作工作台' },
    { href: '/admin/apps', label: '应用管理' },
  ];

  const systemItems = [
    { href: '/admin/accounts', label: '账号管理' },
    { href: '/admin/system', label: '系统配置' },
    { href: '/admin/audit', label: '审计日志' },
    { href: '/admin/logs', label: '运行日志' },
  ];

  let isLogin = $derived(from($page.url.pathname) === '/login');
  let isPublic = $derived(isLogin || from($page.url.pathname).startsWith('/s/'));
  let isApp = $derived(from($page.url.pathname).startsWith('/chat/'));

  function isActive(href: string): boolean {
    const path = from($page.url.pathname);
    return path === href || path.startsWith(href + '/');
  }

  function onDragStart(e: PointerEvent) {
    e.preventDefault();
    const startX = e.clientX;
    const startW = sidebarWidth;
    const move = (ev: PointerEvent) => {
      sidebarWidth = Math.min(420, Math.max(180, startW + (ev.clientX - startX)));
    };
    const up = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
  }

  onMount(async () => {
    const acct = await auth.restore();
    if (isPublic) {
      if (isLogin && acct) await goto(to('/'));
      return;
    }
    if (!acct) await goto(to('/login'));
  });
</script>

{#if isPublic || isApp}
  {@render children()}
{:else}
  <div class="shell">
    <aside class="sidebar" class:open={mobileMenuOpen} style:width="{sidebarWidth}px">
      <a href={to('/')} class="brand">Ontic</a>

      <nav>
        <a href={to('/')} class:active={from($page.url.pathname) === '/'}>总览</a>

        <button
          class="group"
          aria-expanded={adminOpen}
          onclick={() => (adminOpen = !adminOpen)}
        >
          <span>管理后台</span>
          <span class="chevron">{adminOpen ? '▾' : '▸'}</span>
        </button>

        {#if adminOpen}
          {#each adminItems as item (item.href)}
            <a href={to(item.href)} class="sub" class:active={isActive(item.href)}>{item.label}</a>
          {/each}
        {/if}

        <div class="section-label">账号与系统</div>
        {#each systemItems as item (item.href)}
          <a href={to(item.href)} class="sub" class:active={isActive(item.href)}>{item.label}</a>
        {/each}
      </nav>

      <div class="user">
        <div class="user-info">
          <span class="avatar">{$currentAccount?.name?.[0] ?? '?'}</span>
          <div>
            <div class="name">{$currentAccount?.name ?? '未登录'}</div>
            <div class="email">{$currentAccount?.email ?? ''}</div>
          </div>
        </div>
        <button class="logout" onclick={() => auth.logout()}>登出</button>
      </div>
    </aside>

    <div class="resizer" onpointerdown={onDragStart} aria-hidden="true"></div>

    <main>
      <button class="hamburger" onclick={() => (mobileMenuOpen = !mobileMenuOpen)} aria-label="菜单">☰</button>
      {@render children()}
    </main>

    {#if mobileMenuOpen}
      <button class="overlay" onclick={() => (mobileMenuOpen = false)} aria-label="关闭菜单"></button>
    {/if}
  </div>
{/if}

<style>
  :global(body) {
    margin: 0;
    font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
    color: #1a1a2e;
    background: #f7f8fa;
  }

  .shell {
    display: flex;
    min-height: 100vh;
  }

  .sidebar {
    width: 216px;
    flex-shrink: 0;
    background: #1e293b;
    color: #cbd5e1;
    display: flex;
    flex-direction: column;
    position: sticky;
    top: 0;
    height: 100vh;
    overflow-y: auto;
  }

  .brand {
    font-weight: 800;
    font-size: 1.15rem;
    color: #ffffff;
    text-decoration: none;
    letter-spacing: 0.02em;
    padding: 1.1rem 1.25rem 1rem;
    border-bottom: 1px solid rgba(148, 163, 184, 0.15);
  }

  .sidebar nav {
    display: flex;
    flex-direction: column;
    padding: 0.75rem 0;
    gap: 2px;
    flex: 1;
  }

  .sidebar nav a,
  .sidebar nav button.group {
    color: #cbd5e1;
    text-decoration: none;
    font-size: 0.9rem;
    padding: 0.6rem 1.25rem;
    border-left: 3px solid transparent;
    transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
  }

  .sidebar nav a:hover,
  .sidebar nav button.group:hover {
    background: #334155;
    color: #ffffff;
  }

  .sidebar nav a.active {
    background: #4f46e5;
    color: #ffffff;
    font-weight: 600;
    border-left-color: #a5b4fc;
  }

  .sidebar nav a.sub {
    padding-left: 2.3rem;
    font-size: 0.88rem;
  }

  .sidebar nav button.group {
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
    background: none;
    border: none;
    cursor: pointer;
    text-align: left;
    font-family: inherit;
  }

  .sidebar nav .chevron {
    font-size: 0.7rem;
    opacity: 0.7;
  }

  .section-label {
    margin-top: 0.75rem;
    padding: 0.4rem 1.25rem;
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: #64748b;
  }

  .user {
    border-top: 1px solid rgba(148, 163, 184, 0.15);
    padding: 0.9rem 1.1rem;
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
  }

  .user-info {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    min-width: 0;
  }

  .avatar {
    width: 30px;
    height: 30px;
    border-radius: 50%;
    background: #4f46e5;
    color: #fff;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 700;
    font-size: 0.85rem;
    flex-shrink: 0;
  }

  .name {
    color: #fff;
    font-size: 0.85rem;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .email {
    color: #94a3b8;
    font-size: 0.72rem;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .logout {
    background: rgba(148, 163, 184, 0.12);
    border: 1px solid rgba(148, 163, 184, 0.2);
    color: #e2e8f0;
    border-radius: 6px;
    padding: 0.4rem;
    font-size: 0.8rem;
    cursor: pointer;
    transition: background 0.15s ease;
  }

  .logout:hover {
    background: rgba(148, 163, 184, 0.22);
  }

  main {
    flex: 1;
    min-width: 0;
    padding: 2rem 1.75rem;
  }

  .resizer {
    width: 5px;
    flex-shrink: 0;
    cursor: col-resize;
    background: transparent;
    transition: background 0.15s ease;
  }

  .resizer:hover {
    background: #e2e8f0;
  }

  .hamburger {
    display: none;
  }

  .overlay {
    display: none;
  }

  @media (max-width: 768px) {
    .sidebar {
      position: fixed;
      left: 0;
      top: 0;
      bottom: 0;
      width: 260px !important;
      z-index: 40;
      transform: translateX(-100%);
      transition: transform 0.2s ease;
    }

    .sidebar.open {
      transform: translateX(0);
    }

    .resizer {
      display: none;
    }

    .hamburger {
      display: block;
      position: fixed;
      top: 0.85rem;
      left: 0.85rem;
      z-index: 50;
      width: 38px;
      height: 38px;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      background: #fff;
      color: #334155;
      font-size: 1.1rem;
      cursor: pointer;
      box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
    }

    .overlay {
      display: block;
      position: fixed;
      inset: 0;
      z-index: 35;
      background: rgba(15, 23, 42, 0.45);
      border: none;
      cursor: pointer;
    }

    main {
      padding: 4.5rem 1rem 1.5rem;
    }
  }
</style>
