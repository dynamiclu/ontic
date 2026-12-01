<script lang="ts">
  import { onMount } from 'svelte';
  import { accountsApi, type Account } from '$lib/api';

  let accounts = $state<Account[]>([]);
  let error = $state('');
  let notice = $state('');
  let loading = $state(true);

  // 新建表单
  let email = $state('');
  let name = $state('');
  let password = $state('');
  let role = $state<'admin' | 'user'>('user');
  let creating = $state(false);

  // 弹窗：重置密码 / 分配租户
  let modal = $state<{ account: Account; action: 'password' | 'tenant' } | null>(null);
  let modalValue = $state('');
  let modalRole = $state<'owner' | 'member'>('member');
  let savingModal = $state(false);

  async function load() {
    loading = true;
    try {
      accounts = (await accountsApi.list()).accounts;
    } catch (err) {
      error = err instanceof Error ? err.message : '加载失败';
    } finally {
      loading = false;
    }
  }

  function openModal(account: Account, action: 'password' | 'tenant') {
    modal = { account, action };
    modalValue = '';
    modalRole = 'member';
  }

  function closeModal() {
    modal = null;
  }

  async function submitModal(e: SubmitEvent) {
    e.preventDefault();
    if (!modal) return;
    savingModal = true;
    error = '';
    notice = '';
    try {
      if (modal.action === 'password') {
        await accountsApi.patch(modal.account.id, { password: modalValue });
        notice = `已为 ${modal.account.email} 重置密码`;
      } else {
        await accountsApi.assignTenant(modal.account.id, {
          tenant_id: modalValue.trim(),
          role: modalRole,
        });
        notice = `已为 ${modal.account.email} 分配租户 ${modalValue.trim()}`;
      }
      closeModal();
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '操作失败';
    } finally {
      savingModal = false;
    }
  }

  async function create(e: SubmitEvent) {
    e.preventDefault();
    creating = true;
    error = '';
    notice = '';
    try {
      await accountsApi.create({ email: email.trim(), name: name.trim(), password, role });
      email = '';
      name = '';
      password = '';
      role = 'user';
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '创建失败';
    } finally {
      creating = false;
    }
  }

  async function toggleStatus(account: Account) {
    const next = account.status === 'active' ? 'disabled' : 'active';
    try {
      await accountsApi.patch(account.id, { status: next });
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '操作失败';
    }
  }

  async function toggleRole(account: Account) {
    const next = account.role === 'admin' ? 'user' : 'admin';
    try {
      await accountsApi.patch(account.id, { role: next });
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '操作失败';
    }
  }

  onMount(load);
</script>

<section>
  <h1>账号管理</h1>
  <p class="lede">管理员账号与普通用户账号；分配租户、启停、改角色、重置密码。所有操作留审计。</p>

  <form class="create-card" onsubmit={create}>
    <h2>新建账号</h2>
    <div class="fields">
      <input type="email" bind:value={email} placeholder="邮箱" required />
      <input type="text" bind:value={name} placeholder="姓名" required />
      <input type="password" bind:value={password} placeholder="初始密码（≥8 位）" required minlength="8" />
      <select bind:value={role}>
        <option value="user">普通用户</option>
        <option value="admin">管理员</option>
      </select>
      <button type="submit" disabled={creating}>{creating ? '创建中…' : '创建'}</button>
    </div>
  </form>

  {#if notice}<p class="notice">{notice}</p>{/if}
  {#if error}<p class="error">{error}</p>{/if}

  {#if loading}
    <p class="muted">加载中…</p>
  {:else}
    <table>
      <thead>
        <tr>
          <th>邮箱</th>
          <th>姓名</th>
          <th>角色</th>
          <th>状态</th>
          <th class="right">操作</th>
        </tr>
      </thead>
      <tbody>
        {#each accounts as a (a.id)}
          <tr>
            <td>{a.email}</td>
            <td>{a.name}</td>
            <td>
              <span class:badge-admin={a.role === 'admin'} class="badge">{a.role === 'admin' ? '管理员' : '用户'}</span>
            </td>
            <td>
              <span class:badge-off={a.status === 'disabled'} class="badge">{a.status === 'active' ? '启用' : '停用'}</span>
            </td>
            <td class="right">
              <button class="btn" onclick={() => toggleRole(a)}>{a.role === 'admin' ? '降为用户' : '升管理员'}</button>
              <button class="btn" onclick={() => toggleStatus(a)}>{a.status === 'active' ? '停用' : '启用'}</button>
              <button class="btn" onclick={() => openModal(a, 'tenant')}>分配租户</button>
              <button class="btn" onclick={() => openModal(a, 'password')}>重置密码</button>
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  {/if}

  {#if modal}
    <div
      class="overlay"
      role="button"
      tabindex="-1"
      onclick={(e) => { if (e.target === e.currentTarget) closeModal(); }}
      onkeydown={(e) => { if (e.key === 'Escape') closeModal(); }}
    >
      <form class="modal" onsubmit={submitModal}>
        <h2>{modal.action === 'password' ? '重置密码' : '分配租户'} · {modal.account.email}</h2>
        {#if modal.action === 'password'}
          <label>
            <span>新密码（≥8 位）</span>
            <input type="password" bind:value={modalValue} required minlength="8" />
          </label>
        {:else}
          <label>
            <span>租户 ID</span>
            <input type="text" bind:value={modalValue} required placeholder="tenant-a" />
          </label>
          <label>
            <span>角色</span>
            <select bind:value={modalRole}>
              <option value="member">成员</option>
              <option value="owner">所有者</option>
            </select>
          </label>
        {/if}
        <div class="modal-actions">
          <button type="button" class="btn" onclick={closeModal}>取消</button>
          <button type="submit" class="btn primary" disabled={savingModal}>
            {savingModal ? '保存中…' : '保存'}
          </button>
        </div>
      </form>
    </div>
  {/if}
</section>

<style>
  h1 { font-size: 1.75rem; margin: 0 0 0.5rem; }
  .lede { color: #4b5563; margin: 0 0 1.5rem; max-width: 44rem; }

  .create-card { background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 1.25rem; margin-bottom: 1.25rem; }
  .create-card h2 { font-size: 1rem; margin: 0 0 0.75rem; }
  .fields { display: flex; flex-wrap: wrap; gap: 0.6rem; }
  input, select { padding: 0.55rem 0.7rem; border: 1px solid #d1d5db; border-radius: 8px; font-size: 0.9rem; font-family: inherit; min-width: 160px; }
  button { font-family: inherit; cursor: pointer; }
  .fields button { background: #4f46e5; color: #fff; border: none; border-radius: 8px; padding: 0.55rem 1.1rem; font-weight: 600; }
  button:disabled { opacity: 0.6; cursor: not-allowed; }

  .notice { color: #047857; background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }
  .error { color: #dc2626; background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }

  table { width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; overflow: hidden; font-size: 0.9rem; }
  th, td { text-align: left; padding: 0.75rem 1rem; border-bottom: 1px solid #f1f5f9; }
  th { background: #f8fafc; color: #475569; font-weight: 600; font-size: 0.8rem; }
  .right { text-align: right; }
  .badge { display: inline-block; padding: 0.15rem 0.55rem; border-radius: 999px; font-size: 0.75rem; background: #e0e7ff; color: #4338ca; }
  .badge-admin { background: #fef3c7; color: #b45309; }
  .badge-off { background: #f1f5f9; color: #64748b; }
  .btn { background: #fff; border: 1px solid #e2e8f0; border-radius: 6px; padding: 0.3rem 0.6rem; font-size: 0.78rem; color: #334155; margin-left: 0.35rem; }
  .btn:hover { background: #f8fafc; }
  .btn.primary { background: #4f46e5; color: #fff; border-color: #4f46e5; }

  .overlay { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.45); display: flex; align-items: center; justify-content: center; z-index: 50; }
  .modal { background: #fff; border-radius: 12px; padding: 1.5rem; width: 360px; display: flex; flex-direction: column; gap: 1rem; box-shadow: 0 20px 50px rgba(0,0,0,0.25); }
  .modal h2 { margin: 0; font-size: 1rem; }
  .modal label { display: flex; flex-direction: column; gap: 0.35rem; font-size: 0.85rem; color: #374151; }
  .modal input, .modal select { padding: 0.6rem 0.75rem; border: 1px solid #d1d5db; border-radius: 8px; font-size: 0.9rem; font-family: inherit; min-width: 0; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 0.5rem; }
  .muted { color: #9ca3af; font-size: 0.9rem; }
</style>
